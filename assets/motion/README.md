# Detailed 3D exercise demos

Hollow Body Hold illustrates the timed, straight-leg variation. The avatar first settles on the mat, then tucks the pelvis and lifts the shoulder blades and heels. The Side view shows lower-back contact, Front looks down from overhead, and Three-quarter shows the whole hold. The animation holds one pose for five seconds before the avatar lowers. An independent verifier checks the skinned mesh against the mat, knee and elbow extension, symmetric lift, and stable pelvis across 1,129 interpolated samples. [Pinned exercise definition](https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/2510.yaml#L220-L246) · [CrossFit Gymnastics Training Guide](https://assets.crossfit.com/pdfs/seminars/SMERefs/Gymnastics/GymnasticsCourse_SeminarGuide.pdf#page=15) · [Geometry verifier](../../tools/motion/verify_hollow_body_hold.py)

The kneeling Ab Wheel Rollout shows a two-handed grip, both knees planted on a pad, and the wheel rolling straight ahead as the hips and shoulders travel forward. Side shows the reach and return, Front shows both arms and knees, and Three-quarter shows the wheel path. An independent verifier checks the actual mesh across 673 samples. It measures the planted knee contact, both closed grips, and wheel rotation against axle travel. The two verified kneeling listings share this model and retain their distinct workout IDs. [Pinned exercise definition](https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/1573.yaml#L238-L268) · [NSCA technique guide](https://www.nsca.com/globalassets/education/tsac-report/tsac-report-55.pdf#page=17) · [Geometry verifier](../../tools/motion/verify_ab_wheel_rollout.py)

Chin-Up (Underhand) illustrates the straight-bar version with the palms facing the lifter and both thumbs wrapped. The elbows travel down in front of the ribs as the chin approaches the bar, and the legs stay steady through the lowering phase. Front shows grip symmetry and Side shows the elbow path and bar clearance. The original model is shared by the existing chin-up redirects. An independent verifier checks the bar grip and elbow path across 673 interpolated poses and evaluates hand and body mesh contacts in 337 of those poses. [ACE movement reference](https://www.acefitness.org/resources/everyone/exercise-library/190/chin-ups/) · [Pinned exercise definition](https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/152.yaml) · [Geometry verifier](../../tools/motion/verify_chin_up.py)

The [floor push-up](../../app/animations/push-up.glb), [bodyweight hip hinge](../../app/animations/hip-hinge.glb), [right shoulder inward press](../../app/animations/shoulder-internal-rotation-hold.glb), [right heel slide](../../app/animations/knee-warmup-slide.glb), [bodyweight glute bridge](../../app/animations/glute-bridge.glb), [two-leg calf raise](../../app/animations/double-leg-calf-raise.glb), [chair sit-to-stand](../../app/animations/chair-sit-to-stand.glb), [short-range low band row](../../app/animations/low-band-row.glb), [arms-down dead bug](../../app/animations/arms-down-dead-bug.glb), [short curl-up](../../app/animations/short-curl-up.glb), [kickstand hip hinge](../../app/animations/kickstand-hip-hinge.glb), [single-arm band row](../../app/animations/single-arm-band-row.glb), and [banded glute bridge](../../app/animations/glute-bridge-band.glb) share an original clothed avatar, a cel-shaded palette, an articulated skeleton, and orthographic cameras. Select **Enlarge** to open the detailed model. Use **Standard 3D** in the enlarged player to switch to the original procedural demo. The push-up includes an elevated foot-end view. The hinge uses a true front view to show knee alignment and a side view to show hip travel and torso pitch. The shoulder clip frames the upper body so the front view shows the supporting palm approach and the slightly raised right-side view shows the bent right elbow and both hand shapes. The right heel slide uses an overhead view and a slightly raised right-side profile. Both bridges and the short curl-up pair an overhead anatomical front view with a true right-side view. The calf raise, chair rise, and low band row use a standing front view and a true right-side view. The dead bug has an overhead view and a slightly raised right-side view. The kickstand hinge has a raised standing front view and a true right profile. The single-arm row uses a raised front view to show the handover above the anchor bracket, with a slightly raised right profile.

The original mesh, rig, colors, and animation use the repository's [MIT license](../../LICENSE). The floor push-up is the original pilot for continuous garment geometry with blended skin weights. The connected shirt and sleeves follow the shoulders, the trousers flex through the hips and knees, and the shoes bend at their planted forefeet. The hand profile shows the palm heel and splayed fingers in contact. The right shoulder press reuses the joined shirt and blended arm surfaces, with standing shoes and hands shaped for the opposed palms. The right heel slide uses joined trousers with blended hip, knee and ankle weights. The standard pull-up uses the weighted kit and individually rounded fingers that wrap over the bar, with the thumbs hooking underneath. The bodyweight squat uses joined trousers with blended hip, knee and calf-to-ankle transitions. Alternating Reverse Lunges uses joined hip, knee and calf-to-ankle surfaces and retains the split sole that rolls at the rear forefoot. Forearm Side Plank uses joined shoulder, hip and ankle geometry around the left-side supports. Both glute bridges use joined torso and leg geometry shaped to preserve the back and foot supports. The push-up and hinge use the same timeline.

The inline floor push-up follows the Detailed model's four-second loop. Both show a near-straight elbow at the top and the same controlled bottom position. The Standard renderer keeps the rendered palms and forefeet on the floor as the elbows, shoulders and hips move. The pose check compares both cameras with samples from the original model throughout the repetition. [Push-up setup and execution](https://www.nasm.org/resource-center/exercise-library/push-up) · [Inline pose regression](../../tests/motion.test.mjs)

The Band-Resisted Push-Up (`fitnesslog-band-resisted-push-up`) has its own four-second Detailed demo. A long band crosses the upper back below the neck, and the two ends stay under the palms through the lowering and press. Side shows the shoulders and hips moving together. Foot end and Three-quarter show the band path and hand positions. The Three-quarter setup still and the written and spoken cues are also available from the exercise card. [Original model](../../app/animations/band-resisted-push-up.glb) · [UC Berkeley University Health Services form reference](https://uhs.berkeley.edu/sites/default/files/wellness-resistancebandexercises.pdf#page=2)

| Time | Floor push-up | Bodyweight hip hinge |
| --- | --- | --- |
| 0–0.40 s | Setup | Setup |
| 0.40–1.90 s | Lower | Send the hips back |
| 1.90–2.30 s | Bottom hold | Pause in the hinge |
| 2.30–3.60 s | Press | Stand tall |
| 3.60–4.00 s | Reset | Reset |

The push-up pairs an elevated foot-end view with a near-profile side view. The foot-end view shows elbow symmetry and knee and hip alignment. The side view shows the palm staying down, the elbows bending, the shoulders and hips rising together, and the shoes rocking over the toes. The verifier evaluates the exported joint weights and skinned mesh at 60 samples per second. It checks floor clearance, planted points on both hands and shoes, closed mesh edges and blended joint regions. [Avatar source](../../tools/motion/pushup_avatar.py) · [NASM push-up reference](https://www.nasm.org/resource-center/exercise-library/push-up)

The hinge model moves its hips back about 15 cm with both shoes planted, bends both knees symmetrically, and keeps its head aligned with its torso. Its joined training clothes show how the hips fold while the shoulders and head follow the trunk. The four-second loop keeps the original tempo and cues. The verifier checks the heel and forefoot contact areas from the actual shoe mesh. [NSCA Figure 2 and coaching guidance](https://www.nsca.com/contentassets/3d09f06f0b4c4f6fbd8cc382ed1f3d4a/ptq-10.2.1-progressive-strategies-for-teaching-fundamental-resistance-training-movement-patterns.pdf#page=5) · [ACE hip hinge demonstration](https://www.acefitness.org/resources/everyone/exercise-library/33/hip-hinge/)

The right shoulder inward press illustrates a self-resisted isometric internal rotation. The model keeps its right upper arm close to the ribs with the elbow bent about 90°. The left palm moves into contact, the avatar holds the position, and the left hand moves away. The captions identify when the right palm attempts to press toward the abdomen into the left palm. The shoulder, right forearm, and torso stay still. The working right arm has a coral sleeve cuff. The left arm has a blue cuff. The geometry verifier measures the space between projected triangles of the two palms during the approach, hold and release. This is an original, source-referenced form illustration. [NHS Dorset's internal rotation instructions](https://www.mskdorset.nhs.uk/shoulder-pain/shoulder-pain-early-management/#:~:text=Isometric%20Exercises%20-%20internal%20rotation) · [Airedale & Bradford musculoskeletal physiotherapy service leaflet](https://airedalemsk.co.uk/wp-content/uploads/2021/03/MSK-leaflet-non-traumatic-shoulder-instability.pdf#page=3)

During the detailed **Hold**, Front shows two arrows directed toward the point where the palms meet. **R** marks the inward pressure from the working hand. **L** marks resistance from the other hand. Side and Three-quarter show the contact point because the arrows are nearly end-on. The verifier locates the anchors on the two actual palm surfaces and checks their projection in each camera. The existing motion and five-second hold are preserved. [ShoulderDoc isometric internal rotation, p. 53](https://www.musicianshealth.co.uk/shoulderdoc.pdf#page=53) · [NHS isometric internal rotation guidance](https://msk-bexley.nhs.uk/conditions/shoulder-pain/shoulder-instability) · [Geometry verifier](../../tools/motion/verify_shoulder_press.py)

The right heel slide illustrates a supine variation with both legs extended at setup. The avatar bends its right knee while sliding the heel toward its hips, then returns along the same path. The right heel stays on the mat, and the pelvis and left leg stay still. A coral stripe identifies the working leg from both cameras. The overhead view shows the hip, knee and foot alignment. The right-side profile shows the bend and heel support. The verifier measures the rendered sole and the pelvic fabric against the mat across the loop. [East Kent NHS ACL heel slide instructions](https://leaflets.ekhuft.nhs.uk/anterior-cruciate-ligament-acl-injury/html/#:~:text=Gently%20slide%20your%20heel%20up%20and%20down) · [University Hospitals' supine heel slide illustration](https://www.uhhospitals.org/-/media/files/services/orthopedic/posterior-total-hip-hep.pdf#page=2)

The inline Standard demo uses the same four-second loop. It scales the authored leg proportions and heel path to the Standard avatar, keeps the left leg near extension, and rolls each shoe from its grounded heel. The geometry test compares both Standard camera views with samples from the detailed model, including the moving part of the slide, the hold, and the return. The measured angles describe the animation. [Standard renderer test](../../tests/motion.test.mjs)

The bodyweight glute bridge shows the short lift used in Fitness Log. Its loop lasts 5.6 seconds and holds at the top for two seconds to match the narration. The rise, lowering path, speed, and reset dwell follow the original motion. Both heels and forefeet stay flat as the hips lift and lower. The head and upper back stay supported, the arms rest at the sides, and each knee tracks in line with its foot. The overhead view shows the even stance. The side view shows the hip movement and the lower back and pelvis moving together. [ACE Glute Bridge](https://www.acefitness.org/resources/everyone/exercise-library/49/glute-bridge/) · [Worcestershire Acute Hospitals NHS double-leg bridge](https://www.worcsacute.nhs.uk/leaflets/lateral-hip-pain-exercises/#:~:text=Double%20Leg%20Bridge)

Bent-Knee Glute Bridge March (`fitnesslog-bent-knee-glute-bridge-march`) starts with both feet flat and lifts into a bridge. The pelvis stays level while one bent knee lifts, pauses and returns to the mat. Both feet settle before the other knee lifts. The model lowers its hips once both feet are back down. Side shows the held height of the pelvis, Overhead shows the two separate leg paths, and Three-quarter shows the grounded heel and forefoot beside the raised shoe. The original model, poster and narration use MIT. Fitness Log retains the bodyweight-rep catalog entry, its historical WorkoutDB redirect, and its progression from Glute Bridge. [Animated demo](../../app/animations/glute-bridge-march.glb) · [UCSF Bridge Marches](https://sportsrehab.ucsf.edu/sites/g/files/tkssra10961/files/doc/Core_Strengthening_Basics_Protocol_Nov2025.pdf#page=2) · [Navy Fitness Glute Bridge-Marching](https://www.navyfitness.org/modules/media/?__cb=636310530516200000&do=download&id=6a1ab6c0-292d-4ba9-a6d8-449535d39836#page=5)

The 8.8-second bridge march has eleven coached phases. Across 1,057 sampled poses, hip height varies by less than 0.01 mm during the marches and the planted heel and forefoot move less than 0.07 mm. The lifted knee stays between 93° and 99°. The 278,304-byte GLB passed Khronos validation, rebuilt byte for byte and compressed to 81,002 bytes at gzip level 6 with zlib-ng 2.2.4. The verified default offline pack totals 25,061,348 bytes, leaving 104,476 bytes under the 24 MiB limit. Disposable Chrome and WebKit fixtures at 320 and 390 CSS pixels played both holds from all three views, retained the phase on camera changes and verified half-speed looping, local narration controls with a test voice, and the still fallback. The workout fixture used a mock substitution that kept its original sets and reps. [Geometry verifier](../../tools/motion/verify_glute_bridge_march.py)

Skipping - Standard (`oedb-595`) shows a basic two-foot bounce with one forward rope turn per jump. The hands stay beside the hips, the rope goes beneath both feet at the top of a low jump, and both forefeet land together. The 0.75-second cycle repeats continuously. Side shows the timing of the rope pass and the landing. Front shows hand height and the two feet moving together. Three-quarter shows the rope attachment at both handles and the space under the shoes. The original model, poster and narration use MIT. The catalog retains Cerin's OpenExerciseDB CC BY-SA 4.0 attribution and the historical `oedb-993` redirect with timed logging. [Animated demo](../../app/animations/standard-skipping.glb) · [Pinned exercise definition](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/595.yaml) · [Human Kinetics basic bounce step](https://us.humankinetics.com/blogs/excerpt/improve-overall-conditioning-with-these-basic-jump-rope-techniques) · [Coach Chris's single bounce lesson](https://www.thejumpropecoachchris.com/beginner/day-2)

Across 103 sampled poses, the actual rope stays attached at each handle and passes under both shoes with at least 14 mm of clearance. Both feet lift about 52 mm and land together on their actual forefoot contact patches. The model's estimated center of mass projects within the area spanned by the two contact patches in the measured settled poses. The 321,636-byte GLB passed Khronos validation, rebuilt byte for byte and compressed to 102,341 bytes at gzip level 6 with zlib-ng 2.2.4. [Geometry verifier](../../tools/motion/verify_standard_skipping.py) · [Segment mass estimates](https://doi.org/10.1016/0021-9290(95)00178-6)

Chrome 158 at 320 CSS px and WebKit 27.2 at 390 CSS px checked the four coaching phases, half-speed looping, pause retention across all three views, fallback decoding, and individual narration controls with a simulated local voice. The timed entry and separate Backward-Turn Jump Rope entry kept their existing fields. The optional pack had 80 files totaling 24,778,906 bytes, and all decoded file hashes matched the manifest.

Dips (`oedb-194`) shows a bodyweight repetition on fixed parallel bars. Both hands stay closed around the rails and the feet stay suspended. The athlete lowers with the chest tipping forward and the elbows bending back, pauses near elbow height, then presses back to straight-arm support. Side shows depth and the elbow path. Front shows both hands on the rails and an even press. Three-quarter shows the grip, elbow bend and suspended feet together. The original model, poster and narration use MIT. The catalog exercise retains its OpenExerciseDB CC BY-SA 4.0 attribution and existing redirect. [Animated demo](../../app/animations/parallel-bar-dips.glb) · [Pinned exercise definition](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/194.yaml) · [NSCA technique figures](https://www.nsca.com/globalassets/education/tsac-report/tsac-report-46.pdf#page=61) · [CrossFit Gymnastics training guide](https://assets.crossfit.com/pdfs/seminars/SMERefs/Gymnastics/GymnasticsCourse_SeminarGuide.pdf#page=25)

Across 313 sampled poses, both closed grips remain fixed on the 520 mm-wide station. The shoulders descend about 304 mm with the elbows bending from 175° to 88°, and finish within 1 mm of elbow height at the hold. The shoes stay at least 347 mm above the floor, and the knees hold a steady bend. The 343,744-byte GLB passed Khronos validation, rebuilt byte for byte and compressed to 113,463 bytes at gzip level 6 with zlib-ng 2.2.4. [Geometry verifier](../../tools/motion/verify_parallel_bar_dips.py)

Chrome 158 at 320 CSS px and WebKit 27.2 at 390 CSS px checked the five phases, the paused pose across all three views, looping, fallback decoding, and individual narration controls with a simulated local voice. The existing bodyweight rep fields and separate Ring Dips entry were verified. The optional pack had 79 files totaling 24,456,877 bytes, with every manifest hash matching the decoded source files.

Mountain Climbers (`openbody-mountain-climber`) shows a high plank with both palms planted and four alternating knee drives. The shoe on the driving side stays above the mat. The legs exchange while the hips stay steady, then both rear forefeet return to the same spots in the high plank. Side shows the long trunk and the knee path under the torso. Elevated Front shows each knee staying on its own side, and Three-quarter shows the grounded hands and the forward shoe hovering. The original model, poster and narration use MIT. The catalog exercise retains its OpenBody CC0 attribution and the historical `oedb-996` redirect. [Animated demo](../../app/animations/mountain-climbers.glb) · [Pinned hovering-foot instructions](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/996.yaml) · [ACE hovering-toe technique](https://www.acefitness.org/resources/pros/expert-articles/4919/summer-boot-camp-core-workout/) · [ACE trunk and knee cues](https://www.acefitness.org/resources/everyone/blog/5602/10-minute-core-workout/)

Across 277 sampled poses, both rendered palms stayed planted, each advancing shoe cleared the mat by about 55 mm at peak drive, and the hips rose by at most 0.6 mm. Each of the three exchanges lasted 33–50 ms with both palms anchored and both shoes off the mat. The estimated center of mass stayed within the combined palm and forefoot support area at each drive peak. The 293,516-byte GLB passed Khronos validation and compressed to 91,794 bytes at gzip level 6 with zlib-ng 2.2.4. [Geometry verifier](../../tools/motion/verify_mountain_climbers.py)

Chrome 158 at 320 CSS px and WebKit 27.2 at 390 CSS px checked the six coaching phases, the paused pose across all three views, looping, fallback decoding, and individual narration controls with a simulated local voice. The timed floor exercise and the separate feet-on-box variant both retained their original tracking fields.

High-Bar Back Squat (`openbody-squat-barbell-high-bar-45849dfcd0`) shows a controlled repetition from an already-unracked stance. The bar rests across both upper traps, both hands stay closed around the shaft, and the heels and forefeet stay planted. Side shows how the bar travels over the midfoot as the hips descend to about thigh-parallel. Front shows the knees following the toes. Three-quarter looks from behind to show the bar placement and grip. The original model, poster and narration use MIT. The catalog exercise retains its OpenBody CC0 attribution. [Animated demo](../../app/animations/high-bar-back-squat.glb) · [Pinned catalogue movement](https://raw.githubusercontent.com/openbody/openbody-registry/66660efd17364be3e9700997a398a208738403ee/data/exercises.json) · [NSCA technique manual](https://www.nsca.com/contentassets/116c55d64e1343d2b264e05aaf158a91/basics_of_strength_and_conditioning_manual.pdf#page=49) · [High- and low-bar squat study](https://pmc.ncbi.nlm.nih.gov/articles/PMC7706642/)

Across 313 sampled poses, the shaft travels 513 mm vertically and stays within 0.4 mm of the measured midfoot line. Both feet and grips remain fixed. At the hold, the thighs reach 2.4° below parallel. The rendered shaft stays within 2.2 mm of both upper-trap surfaces and clears the neck and head by at least 25.3 mm. The near plate covers part of the wrist in Side, and the rear Three-quarter view exposes the grip and upper shaft. The 359,388-byte GLB passed Khronos validation and compressed to 123,964 bytes at gzip level 6 with zlib-ng 2.2.4. [Geometry verifier](../../tools/motion/verify_high_bar_back_squat.py)

Chrome 158 and WebKit 27.2 at 390 CSS px checked all five phases, the same paused pose across all three views, looping, fallback decoding, and individual narration controls with a simulated local voice. The exercise kept its weight and rep fields, and the full-depth Barbell Full Squat remained a separate catalog entry.

Barbell Hip Thrust (`oedb-294`) shows the upper back pivoting on a fixed, padded bench as both feet drive the hips up. The padded bar travels with the hip crease and both hands hold it steady. The 5.2-second loop starts with the bar already in place, pauses at aligned hips and near-vertical shins, and then lowers with both feet still planted. Side shows the bench contact and the change in hip height. Foot end shows the stance and knees, and Three-quarter shows the bar, pad and bench together. The original model, poster and narration use MIT. The catalog form retains its CC BY-SA 4.0 attribution and credits Bret Contreras. [Animated demo](../../app/animations/barbell-hip-thrust.glb) · [Pinned catalogue movement](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/294.yaml) · [Contreras and colleagues’ technique paper](https://bretcontreras.com/wp-content/uploads/Barbell-Hip-Thrust.pdf#page=2) · [Contreras’ coaching guide](https://bretcontreras.com/how-to-hip-thrust/)

Across 313 sampled poses, the hips rise 315 mm, the soles stay fixed, and the pad stays within 2 mm of the avatar’s clothing on both sides. The side view keeps the hip, knee, padded bar and bench edge visible past the near plate. Chrome 158 and WebKit 27.2 at 390 CSS px checked the phase controls, view switching, looping, fallback image and narration controls with a simulated local voice. The 406,544-byte GLB passed Khronos validation and compressed to 145,807 bytes at gzip level 6 with zlib-ng 2.2.4. [Geometry verifier](../../tools/motion/verify_barbell_hip_thrust.py)

Reverse Crunch opens from Side and offers overhead Front and Three-quarter views. The 4.8-second loop shows the pelvis curling toward the ribs, pausing, and lowering under control. The knees keep their bend and the head and upper back stay supported. Across 577 interpolated samples, the verifier measured a 24° pelvic curl, an 86 mm rise, and less than 0.05 mm of upper-body drift. These figures describe the animation. [ACE Reverse Crunch](https://www.acefitness.org/resources/everyone/exercise-library/76/reverse-crunch/) · [Motion verifier](../../tools/motion/verify_reverse_crunch.py)

The floor Lying Leg Raise (`oedb-376`) shows both legs lifting together, pausing near vertical, and lowering to a heel hover. The pelvis, shoulders, and palms stay steady and the knees hold a small bend. Side shows the change in hip angle and heel clearance, Foot end shows both knees and shoes, and Overhead shows the two palm positions. The 4.85-second loop has five phases and is authored at 60 frames per second. The catalog identifies the bench version separately as `oedb-377`. [Floor exercise definition](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/376.yaml) · [University of Windsor floor technique](https://www.uwindsor.ca/kinesiology/sites/uwindsor.ca.kinesiology/files/apex_manual_oct_2020_-_vision_1.1.pdf#page=62) · [Coach Adam Yale’s technique notes](https://form.adamyale.com/exercises/lying-leg-raise/) · [Primary floor exercise study](https://pmc.ncbi.nlm.nih.gov/articles/PMC4792997/)

The Hanging Knee Raise `oedb-978` shows a fixed-bar overhand hang with long arms and steady shoulders. Both knees rise together, then move higher as the pelvis tucks toward the ribs. The 5.2-second loop pauses at the top and returns to a still hang. Side shows how the tuck follows the knee lift. Front shows the even grip and matching leg paths. Three-quarter shows both the fixed bar and the gap under the feet. The original model, poster and narration use MIT. The catalog entry and its upstream clafal credit retain CC BY-SA 4.0 attribution. [Pinned catalogue movement](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/978.yaml) · [Catalog attribution](../../app/data/CATALOG-LICENSES.txt) · [iF3 knee-raise standard](https://functionalfitness.sport/wp-content/uploads/2026/02/iF3-Movement-Standards-2026.pdf#page=63) · [Catalyst Athletics pelvic-curl cue](https://www.catalystathletics.com/exercise/490/Knees-To-Elbows/)

Across 313 sampled poses, the knees finish 154 mm above the hips and the pelvis tilts a further 24° after the initial lift. The shoulders and both hands stay in place, and the shoes stay at least 409 mm off the floor. The rear-mounted uprights preserve the Side view of both knees. Chrome 158 and WebKit 27.2 at 390 CSS px checked the six named phases, three cameras, looping, and narration controls with a simulated local voice. The 349,812-byte GLB passed Khronos validation and compressed to 115,134 bytes at gzip level 6 with zlib-ng 2.2.4. [Animated demo](../../app/animations/hanging-knee-raise.glb) · [Geometry verifier](../../tools/motion/verify_hanging_knee_raise.py)

The Hanging Leg Raise `oedb-283` shows a still overhand hang, both nearly straight legs rising together to hip height, a brief hold, and a controlled return. Side shows the leg arc and torso. Front and Three-quarter show the closed grips and matching foot paths. The verifier checks 313 poses for knee angle, shoulder and grip stability, bar clearance, and visibility. [Original 3D model](../../app/animations/hanging-leg-raise.glb) · [Blender authoring source](../../tools/motion/build_hanging_leg_raise.py) · [Geometry verifier](../../tools/motion/verify_hanging_leg_raise.py) · [NSCA technique, figures 12–13](https://www.nsca.com/globalassets/education/nsca-coach/nsca-coach-7.1.pdf#page=25)

The Single-Leg Glute Bridge `oedb-1740` shows the right foot flat while the left leg stays extended alongside the working thigh. The hips rise and lower with the pelvis level and the upper back supported. The overhead Front view shows both thighs and the stable pelvis. Side shows the foot, shoulder and head contacts and the change in hip height. Three-quarter shows the two leg positions together. The six-second loop has setup, raise, hold and lower phases. [Animated demo](../../app/animations/single-leg-glute-bridge.glb) · [Pinned catalog form](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/1740.yaml) · [WWL NHS straight-leg bridge illustration](https://www.wwl.nhs.uk/media/.leaflets/69a9852678b102.61814624.pdf#page=4)

The two-leg calf raise shows a steady torso and even rise as both heels lift together. The continuous clothing follows the ankles as the shoes bend at the balls of the feet. Both forefoot patches stay planted throughout the four-second loop. The avatar's left fingertips stay lightly on the fixed counter for balance. The front view shows level hips, even heel travel, and the supporting hand. The side view shows where the sole stays on the floor and how the ankle changes angle. [University Hospitals Coventry and Warwickshire NHS standing calf raise](https://www.uhcw.nhs.uk/download/clientfiles/files/Patient%20Information%20Leaflets/Trauma%20and%20Neuro%20services/Trauma%20and%20Orthopaedics/Achilles%20tendinopathy.pdf#page=7) · [NHS calf raises](https://www.nhs.uk/live-well/exercise/strength-exercises/#calf-raises)

The inline two-leg calf raise follows the same four-second loop and the same Front and Side directions. The rear shoe rotates around the planted forefoot while the ball and forefoot contact patches hold their place. The counter supports the fingertips through the rise and return. The shared GLB also contains the separate left-stance Single-Leg Calf Raise. [Bilateral contact and phase checks](../../tests/motion.test.mjs)

The floor Single-Leg Calf Raise (`oedb-1203`) shows the left-leg example. It shifts onto the left foot before lifting the right foot. After a short pause at the top, the left heel lowers under control before the right shoe returns to the floor. Front shows the transfer and knee alignment, Side shows the grounded forefoot and heel path, and Three-quarter looks from the rear left to keep both feet in view beside the balance counter. Both floor calf raises share one original MIT-licensed avatar, counter, and GLB, with independent animation tracks, cameras, coaching and posters. The step-edge variation has its own catalog entry. [Pinned exercise definition](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/1203.yaml) · [AAOS one-legged calf raise](https://www.orthoinfo.org/bodypart/foot-ankle/foot-and-ankle-conditioning-program/) · [Cambridge University Hospitals single-leg heel raise](https://www.cuh.nhs.uk/patient-information/knee-exercises/) · [Shared GLB](../../app/animations/double-leg-calf-raise.glb)

Across 769 poses in the 6.4-second clip, the left heel rose 88.2 mm and the right shoe stayed at least 108.5 mm above the floor during the raise and lower. The planted forefoot retained a 1,440 mm² contact patch and the working knee held about 9.35° of flexion. The original two-leg scene, binary track values, and camera framing match the previous release. The 274,880-byte shared GLB passed Khronos validation and compressed to 87,707 bytes at gzip level 6 with zlib-ng 2.2.4. [Geometry verifier](../../tools/motion/verify_single_leg_calf_raise.py)

The chair sit-to-stand shows a hands-free rise from the front of a stable, armless chair. Continuous clothing follows the hip and knee bends while the seat supports the avatar and both shoes stay flat. The front view shows the even stance. The side view shows the shift toward the feet, the tall finish, and the slower return to the seat. The six-second loop preserves the original three-second descent. [NHS sit-to-stand guidance](https://www.nhs.uk/live-well/exercise/strength-exercises/#sit-to-stand) · [Royal Wolverhampton NHS illustrated sit-to-stand](https://royalwolverhampton.nhs.uk/wp-content/uploads/2026/04/Back_Pain.pdf#page=9)

The short-range low band row shows each end of the band meeting its closed grip, with both strands joined to a fixed waist-height anchor. The weighted training clothes follow the shoulder and elbow movement throughout the original four-second loop. The avatar keeps its feet planted and its torso upright as both elbows travel toward its sides. The pull stops when the upper arms line up with the torso, then the hands return under control. The front view shows the symmetry and both band spans. The right-side view shows the end of the pull and how the band follows the hands. This is an original, source-referenced form illustration. [Advocate Aurora Health rowing handout](https://ahc.aurorahealthcare.org/fywb/X25974.pdf#page=1) · [Cancer Council NSW standing row](https://www.cancercouncil.com.au/cancer-information/living-well/exercise-cancer/strength-training/strength-training-upper-body/#:~:text=Standing%20row)

The arms-down dead bug shows alternating controlled heel lowers. The model starts with both knees above the hips and the shins parallel to the mat. One heel hovers above the mat while the other leg stays still, then the model returns to tabletop before changing sides. The continuous trousers flex at the hip while the weighted upper body stays on the mat. The overhead view shows the two separate leg paths. The raised side view shows the bent knee, the heel clearance, and the steady pelvis and shoulders. The motion adapts the illustrated heel tap to the shorter range used in Fitness Log. [UCSF Sports Medicine 90/90 with Toe Taps](https://sportsrehab.ucsf.edu/sites/g/files/tkssra10961/files/doc/Core_Strengthening_Basics_Protocol_Nov2025.pdf#page=2) · [MSK Medicine bent-knee dead bug handout](https://mskmedicine.com/wp-content/uploads/2025/06/Patient-Low-Back-Exercises.pdf#page=3)

The short curl-up shows a small lift of the shoulder blades with both knees bent and both feet planted. The lower torso and pelvis stay supported while the weighted upper shirt follows the rib cage as it curls toward the hips. The shirt stays continuous across the bend while both the heel and forefoot of each shoe stay planted. The head follows the chest and the hands stay low by the sides. The overhead view shows the even lift of both shoulders. The right-side view shows the short range and slow return to the mat. [Queen Victoria Hospital NHS curl-up illustration](https://www.qvh.nhs.uk/wp-content/uploads/2015/09/Post-operative-exercises-TRAM-DIEP-0511-v2.pdf#page=9) · [U.S. Veterans Health Library partial curl-up](https://www.veteranshealthlibrary.va.gov/2212062_VA.pdf#page=10)

The kickstand hip hinge shows the asymmetric bodyweight variation. The front foot stays flat while the rear forefoot rests on the floor with the heel raised. The model shifts toward its front leg, sends its hips back, and keeps both hips facing forward. It stands up and changes lead during the original 12-second loop. The weighted clothing is fitted with both feet flat so the seams at the hips and knees can move in either lead. The front view shows separate foot tracks and a level pelvis. The right profile shows the rear heel, gradual knee bend, and rearward hip travel. The verifier checks the front heel and both forefoot patches through each lead. [Hinge Health's unloaded kickstand RDL instructions](https://www.hingehealth.com/resources/articles/hip-extension-exercises/#:~:text=Kickstand%20RDL) · [NSCA Figure 2 and hip-hinge coaching guidance](https://www.nsca.com/contentassets/3d09f06f0b4c4f6fbd8cc382ed1f3d4a/ptq-10.2.1-progressive-strategies-for-teaching-fundamental-resistance-training-movement-patterns.pdf#page=5)

Bodyweight Single-Leg Romanian Deadlift (`oedb-1388`) shows the shift onto one foot, an unloaded hip hinge with the other leg in the air, a controlled return and a two-foot reset before switching sides. Side shows the slight bend of the supporting knee and the long line from torso to trailing leg. Front shows the knee tracking over the supporting foot and the pelvis staying level. Three-quarter shows the whole movement, including the space below the raised shoe. The original model, poster and narration use MIT. The catalog form retains its CC BY-SA 4.0 attribution and credits captive0592. [Animated demo](../../app/animations/single-leg-romanian-deadlift.glb) · [Pinned catalogue movement](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/1388.yaml) · [ACE unloaded technique](https://www.acefitness.org/resources/everyone/exercise-library/329/single-leg-romanian-deadlift/) · [Horton Barbell coaching guide](https://hortonbarbell.com/bodyweight-single-leg-rdl/)

Across 625 sampled poses, both stance shoes stayed fixed while planted. Each raised shoe already cleared the floor by 32 mm when the hinge began and by 380 mm at the hold. The hips moved back 155 mm, the stance knee stayed between 14° and 19.5° of bend, and the pelvis stayed square. The estimated center of mass remained inside the model’s actual footprint by at least 3.6 mm during single-leg support. The 364,352-byte GLB passed Khronos validation and compressed to 134,592 bytes at gzip level 6 with zlib-ng 2.2.4. [Geometry verifier](../../tools/motion/verify_single_leg_romanian_deadlift.py) · [Segment mass estimates](https://doi.org/10.1016/0021-9290(95)00178-6)

Chrome 158 and WebKit 27.2 at 390 CSS px checked all eleven phase labels, the paused pose across all three views, looping, the fallback image, and narration controls with a simulated local voice. The browser fixtures confirmed that the app displays the exercise with bodyweight rep tracking and that the separate dumbbell variation keeps its load field.

The single-arm band row uses a single grip and a fixed waist-height anchor. The model keeps its shoulders level, chest and hips facing forward, and feet planted as the working elbow pulls toward its ribs. The upper arm stops at the torso line while the other arm rests at the side. The model returns the grip forward under control before passing it to the other hand. The same handle stays attached to the band and passes between the two hands during the 12-second loop. Front keeps the handle visible above the anchor during the handover. In the enlarged player, Side shows the right elbow from its working side, and Left side shows the left elbow from its working side. [Physitrack's standing single-arm band row](https://na.physitrack.com/home-exercise-video/resisted-single-arm-row-standing) · [Advocate Aurora Health rowing handout](https://ahc.aurorahealthcare.org/fywb/X25974.pdf#page=1)

The verifier checks both handovers, the anchored band and the planted feet across 721 sampled poses. At both sample times in the left hold, the original Right Side perspective hid all 22 sampled left-elbow surface points. Left side shows all 22 at both holds and at mid-pull. The right profile shows the corresponding elbow points during the right stroke. The new export matches the original mesh, sampled animation, and coaching cues byte for byte. [Geometry verifier](../../tools/motion/verify_single_arm_row.py)

The banded glute bridge adds one continuous resistance loop around both thighs, just above the knees. Both knees track over their feet as the hips lift and lower. The feet, head, and upper back stay supported. The overhead view shows both sides of the band and the even knee spacing. The side view shows the band staying above the knee during the short lift and controlled return. [Montana State University Extension resistance-band bridge](https://www.montana.edu/extension/wellness/physical-activity/strength_training_with_resistance_bands.pdf#page=3) · [UCSF Sports Medicine illustrated double-leg bridge](https://sportsrehab.ucsf.edu/sites/g/files/tkssra10961/files/doc/Knee_Strengthening_Protocol_Nov2025.pdf#page=2)

The supported sideways leg lift shows both sides. The left fingertips stay on a fixed counter while the avatar shifts onto one foot and lifts the other leg sideways with the toes facing forward. The joined trousers follow the moving hip and knee, and the stance shoe stays flat until both feet settle again. Front shows the short lateral arc and level hips. The slightly raised Side view shows the supporting hand and shoe. [Animated demo](../../app/animations/supported-hip-abduction.glb) · [South Tees Hospitals NHS standing hip abduction](https://www.southtees.nhs.uk/resources/hip-abduction-in-standing/) · [Newcastle Hospitals NHS standing hip abduction](https://www.newcastle-hospitals.nhs.uk/services/newcastle-occupational-health-service/information-for-staff/physiotherapy/self-help-leaflets/osteoarthritis-oa-hip-and-knee/#:~:text=Exercise%203b%20%E2%80%93%20Standing%20hip%20abduction)

The right quad hold shows the front thigh tightening as the back of the right knee presses into a small rolled towel. The right heel and pelvis stay fixed, with the left foot planted and knee bent. The towel flattens slightly during the hold and regains its shape during release. The side view shows the heel and knee contacts. The overhead view shows leg alignment and which thigh tightens. [Animated demo](../../app/animations/quad-set.glb) · [Banff Sport Medicine Foundation quad set](https://bsmfoundation.ca/quad-wasting-after-acl-injury-a-prehabilitation-approach/#:~:text=Quad%20set%2Ftowel%20squish) · [MyHealth Alberta quad sets](https://myhealth.alberta.ca/Health/aftercareinformation/pages/conditions.aspx?hwid=bo1601#:~:text=Quad%20sets)

The shoulder blade set uses a continuous weighted shirt with denser geometry and two contrast seams over the upper back. The seams follow both shoulder blades slightly toward the spine and down. Rear shows that small motion while Side shows the still neck and torso, the five-second hold, and the slow release. [Animated demo](../../app/animations/shoulder-blade-set.glb) · [Medway NHS standing scapular setting](https://www.medway.nhs.uk/wp-content/uploads/2024/04/Shoulder-Exercises-Patient-Information-Leaflet.pdf#page=2) · [Worcestershire Acute Hospitals NHS upper-limb exercises](https://www.worcsacute.nhs.uk/leaflets/upper-limb-exercise/)

The shallow wall push-up uses a connected weighted arm from the shoulder to the palm. The short lean keeps both soles on the floor and the palms and finger pads flat against the wall. Rear shows hand spacing and the elbows moving down and out. Side shows shoulder, hip and ankle alignment and the return to standing. [Animated demo](../../app/animations/shallow-wall-push-up.glb) · [NSW Health wall push-up and closer stance](https://cdn.activeandhealthy.nsw.gov.au/assets/Healthy-ageing-resources/Old-resources-2024/Exercise-Manual.pdf#page=13) · [Aneurin Bevan University Health Board illustration](https://abuhb.nhs.wales/files/patient-information-leaflets1/accidents-and-minor-injuries/shoulder-injury-advice-piu1290/#page=2)

The lying alternating heel slide starts with both knees bent. One heel stays in contact with the mat as it slides away, pauses, and returns. The other foot and the pelvis stay still. Overhead shows the two separate leg paths. Side shows the moving heel's contact with the mat. [Animated demo](../../app/animations/supine-heel-slide.glb) · [Leicestershire Partnership NHS physiotherapy Pilates](https://www.leicspart.nhs.uk/wp-content/uploads/2024/08/608-Physio-based-pilates.pdf#page=10) · [Worcestershire Acute Hospitals NHS illustrated variation](https://www.worcsacute.nhs.uk/~documents/documents/patient-information-leaflets-a-z/enhanced-recovery-programme-booklet//?layout=file#page=9)

The lying alternating march lifts one whole foot a short distance and returns it before the other lifts. Both knees start bent, and the head, back and pelvis stay supported. Overhead shows how the knees stay aligned. Side shows the small gap under the rising foot and the still support foot. [Animated demo](../../app/animations/supine-march.glb) · [Melbourne Orthopaedic & Trauma Institute illustrated march](https://moati.com.au/wp-content/uploads/2020/07/Hip-Arthroscopy-Exercises.pdf#page=8)

The banded sideways leg lift puts a continuous loop just above both knees. The avatar uses the counter with one hand and completes a controlled lift on each side with its toes forward. Front shows the band lengthening and the pelvis staying level. The angled Side shows the supporting fingertips and stance foot. The verifier checks the fit around each thigh and tests both spans against the weighted trousers throughout the original ten-second loop. [Animated demo](../../app/animations/supported-hip-abduction-band.glb) · [Sunnybrook Hospital banded standing abduction](https://sunnybrook.ca/wp-content/uploads/2025/11/restricted-weight-bearing-hip-precautions-pr-99505_acc.pdf#page=23) · [Newcastle Hospitals NHS standing supported variant](https://www.newcastle-hospitals.nhs.uk/services/newcastle-occupational-health-service/information-for-staff/physiotherapy/self-help-leaflets/osteoarthritis-oa-hip-and-knee/#:~:text=Exercise%203b%20%E2%80%93%20Standing%20hip%20abduction)

The Dumbbell Bench Press uses two separate dumbbells on a flat bench. The weighted sleeves and wrists follow the press, and the fingers and thumb wrap each shaft. Overhead shows grip symmetry and the small convergence as the weights rise. Side shows each wrist in line with its forearm, both feet planted, and the head, upper back and hips supported. The verifier checks the actual grip and bench contact triangles throughout the original five-second loop. [Animated demo](../../app/animations/dumbbell-bench-press.glb) · [ACE flat dumbbell chest press](https://www.acefitness.org/resources/everyone/exercise-library/19/chest-press/) · [Human Kinetics bench press technique](https://us.humankinetics.com/blogs/excerpt/how-to-perform-a-dumbbell-bench-press)

Flat Barbell Bench Press (`oedb-73`) uses one rigid bar with fixed grip width. The default **Three-quarter** view shows the bar approaching the chest and the pause before the press. **Side** shows the bar path and bench support. **Overhead** shows hand spacing and symmetry. The modeled rep starts above the shoulders with the feet planted and upper back and hips supported. The verifier samples the skinned mesh, rack clearance and bar movement 601 times over the five-second animation. [Animated demo](../../app/animations/flat-barbell-bench-press.glb) · [NSCA bench press technique](https://www.nsca.com/contentassets/24f7e187e9aa4a588439c9612231c7fd/tsac-module-3.0--3.3.pdf#page=19) · [ACE barbell chest press](https://www.acefitness.org/resources/everyone/exercise-library/5/chest-press/)

The Pike Push-Up (`oedb-454`) shows the floor version with both palms and forefeet planted, heels raised and legs long. The forearms stay nearly vertical as the hips and shoulders move forward and the head lowers just ahead of the hands. The head pauses above the mat, then the avatar presses back into the same pike. Side shows the stacked forearms and the head path. Front shows both elbows tracking evenly, and Three-quarter shows the triangle formed by the head and hands at the bottom. The 5.2-second loop has setup, lowering, bottom, press and reset cues. [Pinned catalogue movement](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/454.yaml) · [Floor pike technique](https://nick-e.com/pikepushup/) · [Maximum Potential Calisthenics floor pike instructions](https://www.mpcalisthenics.com/tutorial/pike-push-ups)

The previous demo leaned the forearms 46.7° from vertical at the bottom. The revised model holds them between 5.4° and 6.1° across 313 sampled poses, with the elbows moving less than 15 mm. Both palms and forefeet stay fixed, and the head hovers about 49 mm above the mat at the bottom. The camera check traces rays to the actual mesh to confirm that Three-quarter shows both wrists and the head while the movement is lowered and pressed. [Geometry verifier](../../tools/motion/verify_pike_push_up.py)

Chrome 158 at 320 CSS px and WebKit 27.2 at 390 CSS px checked the exercise in a scheduled Bodyweight + bands Push workout and the Library. Both verified the planned two sets of six, the phase cues, pause retention across all three views, half-speed looping, fallback decoding, and individual narration controls with a simulated local voice. The 247,048-byte GLB passed Khronos validation and compressed to 83,233 bytes at gzip level 6 with zlib-ng 2.2.4.

The Knee Push-Up `oedb-1218` shows both palms and knees resting on the mat. Side follows the shoulders and hips as they lower and rise together around the stationary knees. Front shows the hands and elbows on both sides. The head follows the spine, and the knees, hips and shoulders stay in line in all five phases. The verifier checks the palm and knee contact surfaces across the 5.2-second loop. [Animated demo](../../app/animations/knee-push-up.glb) · [ACE bent-knee push-up](https://www.acefitness.org/resources/everyone/exercise-library/13/bent-knee-push-up/) · [Mayo Clinic modified push-up](https://www.mayoclinic.org/healthy-lifestyle/fitness/multimedia/modified-pushup/vid-20084674)

The Incline Push-Ups demo for `oedb-1111` shows both palms on a fixed 46 cm bench and both forefeet on the floor. Side shows the ankles remaining still as the knees, hips, and shoulders lower and rise in one line. Front shows even hand placement and matching elbow paths. The original 5.2-second loop includes setup, lowering, bottom, pressing, and reset. The verifier samples the skinned mesh against the bench and floor and measures all four contact patches. [Animated demo](../../app/animations/incline-push-up.glb) · [Pinned catalog form](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/1111.yaml) · [NASM Incline Push-Up technique](https://www.nasm.org/resource-center/exercise-library/incline-push-up)

The Band Pull-Apart `openbody-band-pull-apart` shows a standing overhand pull without a fixed anchor. Both arms stay long and the hands move out at upper-chest height. The feet, hips, ribs and head stay steady. A single flat strip runs through both closed grips, rises out of its small sag, and narrows as the span lengthens. Front shows the even pull and both hands. Side shows the distance from the arms-forward start to the hold just in front of the chest. The 5.2-second loop includes a controlled return. [Pinned catalogue movement](https://github.com/openbody/openbody-registry/blob/66660efd17364be3e9700997a398a208738403ee/data/exercises.json) · [Source exercise for the catalogue crosswalk](https://github.com/yuhonas/free-exercise-db/blob/b0eed061e1c832b3ed815fbaa4b45b3cdc14df49/exercises/Band_Pull_Apart.json) · [British Heart Foundation overhand technique](https://www.bhf.org.uk/informationsupport/heart-matters-magazine/activity/resistance-bands) · [South Dakota State Extension chest pull-apart](https://extension.sdstate.edu/sites/default/files/2024-06/MC-03439.pdf#page=1)

Resistance Band Face Pull `oedb-1732` shows both handles starting forward from a fixed face-height anchor, traveling apart as the elbows bend outward, holding briefly, and returning with control. The standing avatar keeps the feet and trunk steady. Front is offset by about 32° to keep the anchor fixture from covering either grip. Side shows the line from anchor to wrist. Three-quarter shows both grips and their connections to the anchor. The geometry checks sample the actual band, fingers, face and fixed fixture through the 5.2-second loop. [Original 3D model](../../app/animations/resistance-band-face-pull.glb) · [Blender authoring source](../../tools/motion/build_resistance_band_face_pull.py) · [NSCA technique, Figure 5](https://www.nsca.com/contentassets/b65087f4bf1a4ae4b3178735dfc0ad56/coach-6.4.1-strength-training-practices-for-rowing-part-1-reducing-injuries.pdf#page=7)

The Dumbbell Split Squat `oedb-1366` shows both weights by the sides and a fixed split stance with the right foot forward. The front heel and forefoot both stay down. The left forefoot remains planted with its heel raised while the left knee stops just above the floor. Front shows the knee tracks and separate foot positions. Side shows both foot contacts, the hip drop, and the pause at the bottom. The 5.2-second clip loops on the displayed lead, and the cues explain how to mirror it. The geometry check samples the actual skinned model and the neutral grip on each dumbbell. [Pinned catalogue movement](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/1366.yaml) · [US Marine Corps Force Fitness dumbbell split squat](https://www.tbs.marines.mil/Portals/230/Force%20Fitness%20Exercise%20Guidebook.pdf#page=44)

Bodyweight Split Squat `oedb-1907` uses a fixed floor stance through each descent and rise. Front shows the knee tracking toward its toes. Side shows the flat front foot, raised rear heel and back knee hovering above the floor. Three-quarter shows the two steps that switch the lead leg after the rep. The 12-second loop shows each lead and returns to the starting stance. The geometry test checks front-sole and rear-forefoot contact, the raised rear knee and floor clearance during the side changes. [Animated demo](../../app/animations/bodyweight-split-squat.glb) · [Blender authoring source](../../tools/motion/build_bodyweight_split_squat.py) · [Geometry verifier](../../tools/motion/verify_bodyweight_split_squat.py) · [ACE static-stance lunge](https://www.acefitness.org/resources/everyone/blog/5257/4-lower-body-movements-for-beginners/?topicScope=fitness)

Bodyweight Bulgarian Split Squat `oedb-988` shows both lead legs, with the rear instep resting on a bench and the front heel and forefoot planted through each descent and rise. The 14-second loop includes the steps between sides. Side shows both contact surfaces and depth, Front shows the knee and foot alignment, and Three-quarter keeps both feet visible during the switch. The geometry verifier samples 841 poses for floor and bench clearance and the visibility of the contacts in all three views. The retired `oedb-989` identifier opens the same model while keeping its recorded sets. [Original 3D model](../../app/animations/bodyweight-bulgarian-split-squat.glb) · [Blender authoring source](../../tools/motion/build_bodyweight_bulgarian_split_squat.py) · [Geometry verifier](../../tools/motion/verify_bodyweight_bulgarian_split_squat.py) · [Swiss Armed Forces form reference](https://mil-sport.ch/en/topics/exercise/7707)

The Prone Y-W-T Raises illustration follows the existing bodyweight catalogue entry `oedb-1083`. The avatar looks towards the mat and lifts the upper chest slightly with its hips and feet supported. The arms stay lifted as both elbows bend towards the ribs to form the W, then extend laterally into the T. The thumbs face up at the diagonal Y and the lateral T. Overhead shows the three outlines. The raised Side view shows the small lift and the stationary lower body. The player can seek to each named position and to the transitions between them. The 10.6-second playback shows the sequence and the controls keep the existing set and rep logging. [Pinned catalogue movement](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/1083.yaml) · [UCSF Sports Medicine prone T, W and Y illustrations](https://sportsrehab.ucsf.edu/sites/g/files/tkssra10961/files/doc/Shoulder_Strengthening_Nov2025.pdf#page=2)

The Dumbbell Floor Press shows the bilateral bent-knee version. The feet, hips, upper back and head stay planted. Both dumbbells lower together until the backs of the upper arms touch the mat, with wrists directly over elbows. A short pause separates lowering and pressing. Overhead shows both elbow paths and grips. The raised Side view shows upper-arm contact and the still hips and legs. The verifier checks the actual floor contact patches and hand-to-handle clearance across the five-second loop. [Animated demo](../../app/animations/dumbbell-floor-press.glb) · [Physitrack bent-knee floor press](https://na.physitrack.com/home-exercise-video/dumbbell-floor-press) · [University of Evansville controlled floor contact](https://gopurpleaces.com/sports/2009/6/8/GEN_0608090543)

The Barbell Romanian Deadlift starts tall with a symmetrical stance and double-overhand grip. The fingers and thumbs wrap the shaft while the weighted sleeves, wrists, and trousers follow the hinge. Front shows both hands and feet. The angled Side shows the hips moving back, the bar staying close to the legs as it passes just below the knees, and the hips returning to standing. The verifier checks the actual hand and trouser triangles, planted soles, and plate clearance through the original four-second loop. [Animated demo](../../app/animations/barbell-romanian-deadlift.glb) · [NSCA technique manual excerpt](https://www.nsca.com/education/articles/kinetic-select/romanian-deadlift-rdl/) · [ACE technique guide](https://www.acefitness.org/continuing-education/prosource/january-2016/5767/ace-technique-series-romanian-deadlift/)

Conventional Deadlift `oedb-184` shows a bilateral straight-bar lift from the floor with a double-overhand grip. Side shows the plates leaving the floor, the bar clearing the knees, and the controlled return after a brief standing pause. Front shows the even stance and both hands gripping outside the legs. Three-quarter shows the two floor contacts and the bar's clearance at setup. The 4.8-second loop pauses at setup, lockout, and after the plates settle. The original model, poster and narration use MIT. The catalog entry retains OpenExerciseDB's CC BY-SA 4.0 attribution and the pinned definition retains its upstream wger.de CC BY-SA 3.0 credit. [Animated demo](../../app/animations/conventional-deadlift.glb) · [Pinned catalogue movement](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/184.yaml) · [Catalog attribution](../../app/data/CATALOG-LICENSES.txt) · [NASM technique](https://www.nasm.org/resource-center/exercise-library/barbell-deadlift) · [CrossFit technique](https://www.crossfit.com/essentials/the-deadlift?topicId=article.201812301245)

Kettlebell Swing `oedb-960` shows the two-handed version with the bell starting on the floor in front. Hike the bell high between the thighs, extend the hips and let the bell float to chest height. Hinge again as it passes close to the hips, then guide it to the floor after the second swing. Side shows the hip drive and bell path, Front shows the stance and two grips, and Three-quarter shows how the handle and bell turn together. The original model, poster and narration use MIT. The catalog entry and its upstream clafal credit retain CC BY-SA 4.0 attribution. [Pinned catalogue movement](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/960.yaml) · [Catalog attribution](../../app/data/CATALOG-LICENSES.txt) · [ACE two-handed swing](https://www.acefitness.org/continuing-education/certified/january-2025/8788/the-ace-do-it-better-series-the-two-handed-kettlebell-swing/) · [CrossFit Journal chest-height swing](https://library.crossfit.com/premium/pdf/51_06_Swing.pdf#page=2)

The verifier checked 289 poses and 577 palm positions across the 4.8-second loop. Both soles stayed planted, the hips traveled 179 mm back as the knees moved 22 mm, and the bell's center was 162 mm below the shoulders at the top. The closed grips cleared the fitted shaft by 0.54 mm. The bell body cleared the avatar by at least 2 mm, and the handle cleared the surrounding body by at least 1 mm outside the grips. Chrome 158 and WebKit 27.2 at 390 CSS px checked the ten named phases, the three views, looping, and the local narration controls with a simulated voice. The 373,908-byte GLB passed Khronos validation and compressed to 114,013 bytes at level 6 with zlib-ng 2.2.4. [Animated demo](../../app/animations/kettlebell-swing.glb) · [Geometry verifier](../../tools/motion/verify_kettlebell_swing.py)

Overhead Press `oedb-687` shows the strict standing barbell press. Start with the shaft across the fronts of the shoulders and both hands in a closed overhand grip. Side shows the chin moving back as the bar passes the face, then returning under the bar at lockout. Front shows the even grip and planted stance. Three-quarter shows both arms guiding the level bar. The 5.2-second loop starts and finishes in the front rack with both feet planted. The original model, poster and narration use MIT. The catalog entry and its upstream Vazco credit retain CC BY-SA 4.0 attribution. [Pinned catalogue movement](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/687.yaml) · [Catalog attribution](../../app/data/CATALOG-LICENSES.txt) · [CrossFit shoulder press](https://www.crossfit.com/essentials/the-shoulder-press) · [CrossFit Level 1 training guide](https://library.crossfit.com/free/pdf/CFJ_English_Level1_TrainingGuide.pdf#page=182)

The verifier checked 313 poses at 60 Hz. The hips and legs stayed still, the bar rose 602 mm and finished 7 mm from the supporting midfoot line. The shaft cleared the modeled face by at least 28 mm on both passes and returned to within 0.62 mm of both shoulder support patches. Chrome 158 and WebKit 27.2 at 390 CSS px checked the five named phases, the three views, looping, and the narration controls with a simulated local voice. The 366,032-byte GLB passed Khronos validation and compressed to 123,210 bytes at level 6 with zlib-ng 2.2.4. [Animated demo](../../app/animations/barbell-overhead-press.glb) · [Geometry verifier](../../tools/motion/verify_barbell_overhead_press.py)

Dumbbell Romanian Deadlift completes the five-exercise Minimal equipment A starter. The four-second loop shows an overhand grip on two separate weights, with both soles planted and the hips traveling back as the weights descend close to the legs. Front shows even knee and dumbbell movement. Side shows how little the knees bend compared with the hips. Three-quarter shows both grips and the shape of the hinge. The U.S. Marine Corps example matches the grip shown, and NASM describes the shared hinge mechanics using a neutral grip. [Animated demo](../../app/animations/dumbbell-romanian-deadlift.glb) · [U.S. Marine Corps exercise demonstration](https://www.dvidshub.net/video/548459/dumbbell-romanian-deadlift) · [NASM exercise library](https://www.nasm.org/resource-center/exercise-library/dumbbell-romanian-deadlift)

The seated machine Chest Press `oedb-129` appears in both Full gym starter workouts. The setup shows mid-chest neutral grips, supported upper back and planted feet. Front shows both handles traveling together, Side reveals the forward press and controlled return, and Three-quarter shows the closed grip and the machine links. The original 4.8-second loop pauses with a small elbow bend. Two linked arms keep each handle vertical. [Animated demo](../../app/animations/machine-chest-press.glb) · [NASM form guide](https://www.nasm.org/resource-center/exercise-library/chest-press-machine) · [Mayo Clinic exercise demonstration](https://www.mayoclinic.org/healthy-lifestyle/fitness/multimedia/chest-press/vid-20084687) · [Pinned exercise record](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/129.yaml)

The seated cable **Lat Pulldown** uses the existing Full gym B entry `openbody-lat-pulldown-cable-e54b244975`. Front shows where to grip and both elbows moving together. Side shows the slight fixed torso lean, planted feet, supported thighs, and the bar staying in front of the head. Three-quarter shows how the cable connects the bar and weight stack. The original loop takes 4.8 seconds and pauses near the upper chest before a controlled return. [Animated demo](../../app/animations/cable-lat-pulldown.glb) · [ACE seated lat pulldown](https://www.acefitness.org/resources/everyone/exercise-library/158/seated-lat-pulldown/) · [Mayo Clinic exercise demonstration](https://www.mayoclinic.org/healthy-lifestyle/fitness/multimedia/lat-pull-down/vid-20084683) · [NASM form guide](https://www.nasm.org/resource-center/blog/training/the-biomechanics-of-the-lat-pulldown-muscles-grip-and-form)

Cable **Pallof Press** `oedb-1194` completes the detailed library for Full gym A. The model stands with the left side to the chest-height pulley, plants both feet, and presses the two-handed grip straight ahead while the hips and ribs stay forward. Front shows the centered handle and steady posture, Side shows the press and return, and Three-quarter shows the D-handle and moving cable. The five-second loop includes a pause at full reach with softly bent elbows. [Animated demo](../../app/animations/cable-pallof-press.glb) · [ACE standing anti-rotation press](https://www.acefitness.org/resources/everyone/exercise-library/332/standing-anti-rotation-press/) · [NSW Ambulance exercise guide](https://www.ambulance.nsw.gov.au/__data/assets/pdf_file/0004/956362/Medic-Fit-Program-Guide-July-2020.pdf#page=106) · [Strength and Conditioning Journal exercise technique](https://doi.org/10.1519/SSC.0000000000000596)

Leg Press `oedb-371` shows a seated machine with a moving footplate and weight stack in Full gym A. The 5.2-second loop shows an even press through both feet and a controlled return. Front shows both knees tracking in the direction of the toes. Side shows the planted heels, supported hips and upper back, and the knees staying slightly bent at the top. Three-quarter shows both hands around the grips and the carriage moving along the rails. [Original Leg Press model](../../app/animations/machine-leg-press.glb) · [ACE seated leg press](https://www.acefitness.org/resources/everyone/exercise-library/154/seated-leg-press/) · [Mayo Clinic machine leg press](https://www.mayoclinic.org/healthy-lifestyle/fitness/multimedia/leg-press/vid-20084684) · [NASM leg press](https://www.nasm.org/resource-center/exercise-library/leg-press)

Seated Leg Curl Machine `oedb-2495` in Full gym A and Leg Extension `oedb-369` in Full gym B share a seated selectorized machine model. In both, line your knees up with the machine pivot and stay against the backrest. Curl shows a thigh restraint just above the knees and a roller behind the lower calves. Bend both knees to draw the roller down and back, then straighten them slowly. Extension shows the roller low on the fronts of the shins. Raise it by straightening both knees, stop just short of locking them, then lower slowly. Side shows the pad placement and knee arc. Front shows both legs moving together. Three-quarter shows the seat supports, roller and rising weight stack. [Life Fitness machine instructions](https://kb.cybexintl.com/Product_Info/Life_Fitness_Circuit_Series_Machine_Use_Instructions.pdf#page=2) · [Life Fitness two-in-one machine](https://www.lifefitness.com/en-us/catalog/strength-training/selectorized/axiom-series-seated-leg-curl-extension) · [NASM seated leg curl](https://www.nasm.org/resource-center/exercise-library/seated-leg-curl)

The seated knee builder sets near-zero floating-point roundoff to zero in the densely keyed rotation and translation tracks. The export retains its 60 Hz keys, supports, camera settings, and geometry. This keeps both clips below the 150 KiB serving target across the tested gzip libraries. [Export step](../../tools/motion/compact_seated_knee_motion.py)

Machine Back Extension `oedb-1143` in Full gym B shows a 45-degree Roman chair. The split pads support the upper thighs below the hip crease, and both soles and ankles stay braced against their supports. Fold your arms and hinge from the hips at a controlled depth, then raise your torso until it lines up with your legs. Side shows the hip movement and the finish. Front shows both legs and the folded arms. Three-quarter shows the pad placement and the fixed platform. [Children’s Hospital Los Angeles Roman chair demonstration](https://www.chla.org/sites/default/files/atoms/files/CHLA-COC-Core-Strength-and-Flexibility-Exercises.pdf#page=5) · [Life Fitness 45-degree bench assembly](https://s3-us-west-2.amazonaws.com/files-hydra/Life%20Fitness/Diagrams/Manuals/16021-01.PDF#page=3)

Dumbbell Lateral Raise `oedb-348` completes detailed demo coverage for Minimal equipment B. The avatar keeps both soles planted, maintains a small bend in the elbows and raises both dumbbells to just below shoulder height. Front shows both loads rising evenly. Side shows the slight forward path and the stationary torso. Three-quarter shows the closed grip and the slight upward tip of the front ends at the top. The 4.4-second loop includes a pause at the top and a controlled return. [Animated demo](../../app/animations/dumbbell-lateral-raise.glb) · [ACE lateral raise](https://www.acefitness.org/resources/everyone/exercise-library/26/lateral-raise/) · [University of Hong Kong strength guide](https://cse.hku.hk/document/exercises-FHSC-Shoulders.pdf#page=4) · [Pinned exercise record](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/348.yaml)

Standing Calf Raises `oedb-622` shows a shoulder-pad machine in Full gym B. The 4.8-second loop shows both forefeet supported along the rear edge of the tread, both heels rising and lowering together, and a slight bend held at both knees. Front shows the even stance and pads. Side shows the heel path relative to the platform. Three-quarter shows the guide rails and selectorized load moving with the pads. [Original standing machine calf raise model](../../app/animations/standing-machine-calf-raise.glb) · [Lehigh University weight-training circuit](https://lehighsports.com/documents/download/2017/3/1/Machine_Circuit_Info_SAMEDIT.pdf#page=5) · [Uniformed Services University Navy fitness guide](https://champ.usuhs.edu/sites/default/files/2020-03/navysealfitnessguide.pdf#page=291)

The Seated Cable Row uses a narrow two-handed handle and a low pulley. Its weighted sleeves and wrists follow the pull, and four curled fingers and a thumb wrap each grip. Three-quarter shows both soles braced against the inclined plates and the cable leading to the handle. Side shows the handle moving toward the lower ribs and the elbows tracking beside the torso. Front shows both hands pulling evenly. The verifier checks the supported pelvis, grip triangle clearance, and the fixed pulley connection throughout the original six-second loop. [Animated demo](../../app/animations/seated-cable-row.glb) · [ACE seated row](https://www.acefitness.org/resources/everyone/exercise-library/48/seated-row/) · [Life Fitness low-row instructions](https://www.lifefitness.com.au/sb-assets/292045577297161/x/cba654c08b/cable-motion-manual-11-08a-1-56.pdf#page=17)

The Single-Arm Dumbbell Row shows the right side in a standing three-point stance. Both soles and the left palm stay planted while the elbow draws toward the hip. The ribs and pelvis hold their angle, and the fingers and thumb stay wrapped around the single dumbbell. Three-quarter shows the support and grip together. Side shows the upward and backward path. Front shows the fixed torso and foot placement. The verifier checks the actual support and grip surfaces through the five named phases. [Animated demo](../../app/animations/single-arm-dumbbell-row.glb) · [The Football Association three-point row](https://www.thefa.com/~/media/files/pdf/st-georges-park/fa-learning/training-in-winter-strength-programme-referees-mag-21.ashx#page=22) · [NSCA supported rowing variation](https://www.nsca.com/contentassets/1cf6f81b246549cfa07473dbd8516ff1/ptq-9.4.3-resistance-training-progressions-for-the-older-adult-pulls-and-rows.pdf#page=2)

The Bent Over Two-Dumbbell Row shows both feet planted with softly bent knees and the hips held back. The weights hang beneath the shoulders with palms facing inward, then move toward the waist as the elbows draw back together. Front shows a level stance and symmetric pull. Side shows the fixed hinge and the path of the elbows. Three-quarter shows both grips. The 5.2-second loop covers setup, pull, hold, and lower. [Animated demo](../../app/animations/bent-over-two-dumbbell-row.glb) · [U.S. Navy NOFFS two-dumbbell exercise](https://www.navyfitness.org/modules/media/?__cb=636307946256800000&do=download&id=cd04b178-26f4-48c8-931f-ec7649030146#page=72) · [WWL NHS unsupported row](https://www.wwl.nhs.uk/pdfreader/accessiblePDF/cnv-wwl-68ca8bceae1056.12653121#page=14) · [Fitbod technique guide](https://fitbod.me/exercises/Dumbbell-Bent-Over-Row)

The Bodyweight Squat shows both shoes planted through the descent and rise. Front shows the knees following the toe direction. Side shows the hips moving back and down, the shins moving forward, and the torso inclination. Soft lighting baked into the vertex colors shapes the shirt and trousers. A subtle outer-leg seam helps trace the knee bend. The finish uses the same scene primitive and runs on the existing unlit material. The verifier measures flat heel and forefoot patches from the actual mesh and tracks hip, knee and ankle motion across the loop. [Animated demo](../../app/animations/bodyweight-squat.glb) · [ACE Bodyweight Squat](https://www.acefitness.org/resources/everyone/exercise-library/135/bodyweight-squat/) · [NASM squat biomechanics](https://www.nasm.org/resource-center/blog/training/biomechanics-of-the-squat)

Band Terminal Knee Extension shares the squat avatar mesh and inverse-bind data. It has its own skeleton, animation, cameras, and scene. The right shoe stays planted while the knee moves from 18.5° of flexion to about 2° and returns. Its verifier samples 301 poses and checks the soles, the fixed anchor, the changing band spans, and the band’s clearance from the posterior leg geometry. The authoring tool can extract the original squat-only asset byte for byte from the shared file, so each movement has an independently verifiable build. [Shared animated asset](../../app/animations/bodyweight-squat.glb) · [UCSF Health standing knee extension](https://sportsrehab.ucsf.edu/sites/g/files/tkssra10961/files/doc/Knee_Strengthening_Protocol_Nov2025.pdf#page=1) · [ColumbiaDoctors standing knee extension](https://www.columbiadoctors.org/health-library/multimedia/short-arc-terminal-knee-extension-standing/)

The Pull-Up shows a fixed overhand grip and a controlled ascent and descent. Front shows equal elbow travel and the grip width. Side shows chin clearance and the steady lower body. **Grip close-up** in the enlarged player keeps the two views and phase and temporarily hides the rack frame so the fingers and thumbs are visible. The geometry verifier samples at 60 Hz and checks actual skinned triangles against the cylindrical bar. [Animated demo](../../app/animations/pull-up.glb) · [NASM Pull-Up](https://www.nasm.org/resource-center/exercise-library/pull-up) · [Published shoulder kinematics during pull-up techniques](https://doi.org/10.1016/j.jsams.2015.08.002)

The Band-Assisted Pull-Up has a 5.5-second loop showing one repetition with the right shoe seated in a closed band loop. The band stays fixed at the bar, shortens on ascent, and lengthens on descent. Front frames both hands and shoes. Side shows chin clearance and the controlled return. Three-quarter shows the band at the bar and foot. The verifier samples the rendered hand, bar, loop, and shoe geometry at 60 Hz. [Animated demo](../../app/animations/band-assisted-pull-up.glb) · [NASM Band Assisted Pull-Up](https://www.nasm.org/resource-center/exercise-library/band-assisted-pull-up) · [PureGym assisted pull-ups](https://www.puregym.com/exercises/back/pull-up/assisted-pull-ups/)

The Negative Pull-Up shows both shoes supported at the top, then lifting and clearing the platform before the shoulders descend. Front shows the closed overhand grip and elbow symmetry. Side shows the platform, clearance under the feet, and the finish in a steady hang. The six-second clip cuts from the finish to the supported setup. The verifier samples the authored motion at 60 Hz and checks the actual sole and grip geometry. [Animated demo](../../app/animations/negative-pull-up.glb) · [ACE Negative Pull-Ups](https://www.acefitness.org/resources/pros/expert-articles/6467/fast-and-efficient-upper-body-training/) · [Step and overhand grip reference](https://yogiathletics.com/library/negative-pull-up)

The Kneeling Band Lat Pulldown shows a long band with two neutral-grip handles from a fixed high anchor. Front shows both elbows tracking evenly. Side shows the handles staying in front of the upper chest and the ribs staying above the hips and knees. Three-quarter shows both hand wraps and where the two band branches meet the fixture. The verifier measures skin and handle clearance, contact on the mat, elbow motion, and the band length and anchor contact through the full six-second loop. [Animated demo](../../app/animations/kneeling-band-lat-pulldown.glb) · [ACE Kneeling Lat Pulldown](https://www.acefitness.org/resources/everyone/exercise-library/35/kneeling-lat-pulldown/) · [NCHPAD elastic-band setup and motion](https://www.nchpad.org/resources/strengthening-exercises-with-weights-and-elastic-resistance-bands/#)

The Low Platform Step-Up shows the right foot moving onto a stable 15 cm deck and staying flat while the hips rise. The left foot hovers in the balance position, then returns to the floor before the right foot. Front shows the knee tracking over its foot, Side shows the elevation and order of contacts, and Three-quarter shows both shoes against the edge of the step. The 7.2-second clip is authored at 60 frames per second. Its verifier measures support patches, knee angle, and floor and platform clearance throughout the loop. [Animated demo](../../app/animations/low-platform-step-up.glb) · [AAOS step-up form](https://www.orthoinfo.org/staying-healthy/fitness--exercise/knee-exercises/) · [NHS Fife alignment](https://www.nhsfife.org/media/qrlay62e/knee-osteoarthritis-english.pdf#page=9)

Scapular Pull-Ups show the short change from a steady hang to an active hang. Both palms stay closed around the same fixed bar. The shoulders move down and slightly together relative to the upper body, the elbows remain nearly straight, and the head, torso and legs lift together without swinging. Rear frames the hips, shoulder blades and hands closely. Side and Front show the whole body and both feet above the floor. The verifier measures the fixed grip and the shoulder-blade area of the shirt through the five named phases. [Animated demo](../../app/animations/scapular-pull-up.glb) · [U.S. Army Straight-Arm Pull](https://co.ng.mil/Portals/25/H2F/ATP%207-22.02%20Workouts.pdf#page=101) · [PhysioPrint scapular pull-up](https://www.physioprint.org/en/exercise/scapular-pull-up)

The Inverted Row shows a closed overhand grip and both heels planted beneath a fixed low bar. Overhead shows grip width and even elbow travel. The slightly raised Side view shows the chest and hips rising together and lowering while the head follows the spine. The five-second loop includes five named phases. The verifier measures actual heel support patches and hand and torso clearance from the bar at 60 Hz. [Animated demo](../../app/animations/inverted-row.glb) · [ACE inverted-row study method](https://www.acefitness.org/continuing-education/certified/april-2018/6959/ace-sponsored-research-what-is-the-best-back-exercise/) · [Published two-foot, overhand variation](https://pubmed.ncbi.nlm.nih.gov/26422610/)

The Standing Anti Rotation Hold uses a fixed resistance band to one side and a shared two-hand grip. Both feet stay planted, the knees stay softly bent, and the hips and shoulders face forward as the arms reach, hold, and return. Front shows the side anchor and square stance. The angled Side view shows the reach and return. The 6.5-second loop illustrates the hold on one side. Fitness Log keeps the exercise’s timed logging. [Animated demo](../../app/animations/standing-anti-rotation-hold.glb) · [PhysioPrint standing band hold](https://www.physioprint.org/en/exercise/standing-band-pallof-press) · [Virginia Mason Franciscan Health antirotation press](https://www.vmfh.org/content/dam/vmfhorg/images/our-services/neuro/spine_tips/VMFH_Spine_Strengthening.pdf#page=1)

The Forearm Plank shows the setup and return from the knees with both forearms supported. The joined sleeves and trousers move with the elbows and knees. Side shows the shoulder, hip, and ankle alignment during the hold. Overhead shows the two forearms resting on the mat and the symmetric stance. [Animated demo](../../app/animations/forearm-plank.glb) · [NASM Plank](https://www.nasm.org/resource-center/exercise-library/plank) · [AAOS plank illustration](https://www.orthoinfo.org/globalassets/pdfs/spine-conditioning-program_3-20-25.pdf#page=5)

High Plank shows the palms and forefeet staying planted as the knees lift, a straight-arm hold, and a return to the mat. Side shows the shoulder stack and body line. Front and Three-quarter show the paired hand and foot positions. The onset and end of the example hold have named timeline phases. [Animated demo](../../app/animations/high-plank.glb) · [NASM Straight-Arm Plank](https://www.nasm.org/resource-center/exercise-library/straight-arm-plank) · [UW Medicine plank instructions](https://rightasrain.uwmedicine.org/body/exercise/how-plank-you-mean-it?page=1)

Side Plank shows the stacked-feet hold on the left forearm, with the supporting elbow below the shoulder. Three-quarter shows the forearm and foot supports. Side shows hip height and head-to-heel alignment. Both legacy catalog IDs resolve to the same exercise and left-side demonstration. The model shows a coral cuff on the supporting arm. The verifier measures its actual forearm patch on the mat and the weighted skin throughout the hold. [Animated demo](../../app/animations/side-plank.glb) · [NASM Side Plank](https://www.nasm.org/resource-center/exercise-library/side-plank)

Alternating Reverse Lunges shows a backward step onto the rear forefoot, a controlled bend of both knees, and the return to standing before changing sides. Side opens with the front heel, rear forefoot and lowering path in view. Front shows the lead knee and foot direction. In the enlarged player, Three-quarter shows both foot contacts during either hold. A coral trim marks the right leg in both halves of the loop. The verifier measures the blended rear-knee surface and both foot contacts, then checks that the actual heel, forefoot and knee surfaces are visible from the coaching views. [Animated demo](../../app/animations/reverse-lunge.glb) · [Geometry verifier](../../tools/motion/verify_reverse_lunge.py) · [Pinned exercise definition](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/1102.yaml) · [ACE Backwards Lunge](https://www.acefitness.org/resources/pros/expert-articles/5818/5-lunge-variations-you-need-to-try/) · [Navy Fitness Reverse Lunge – Alternating](https://www.navyfitness.org/modules/media/?__cb=636307946256800000&do=download&id=cd04b178-26f4-48c8-931c-ec7649030146#page=42)

Alternating Forward Lunge shows the lead heel touching first, the lead forefoot settling, and the rear forefoot staying on the same spot as the rear heel rises. Both knees bend as the hips lower. The front foot pushes back to the original stance before the other leg leads. Side shows the contact order, Front shows both foot tracks and knee alignment, and Three-quarter shows the depth and rear heel. The eight-second loop is authored at 60 frames per second. [Animated demo](../../app/animations/forward-lunge.glb) · [ACE no-equipment Forward Lunge](https://www.acefitness.org/resources/everyone/exercise-library/94/forward-lunge/) · [Forward lunge biomechanics study](https://doi.org/10.2519/jospt.2017.6336)

Side Lunge `oedb-986` starts in a wide stance. Both heels and forefeet stay on the floor as the hips move back and toward the bending knee. The opposite leg stays long. The avatar returns to the same wide standing position before loading the other side. The 8.4-second loop opens in Front to show knee tracking on both sides. Side shows the hip hinge, and Three-quarter shows how the hips shift over the planted feet. The original model, poster and narration use MIT. The catalog retains its CC BY-SA 4.0 attribution and Feeel contributor credits. [Pinned left-side definition](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/986.yaml) · [Pinned right-side definition](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/987.yaml) · [Catalog attribution](../../app/data/CATALOG-LICENSES.txt) · [ACE feet-stationary progression](https://www.acefitness.org/continuing-education/certified/march-2018/6918/plyo-progressions-for-personal-training/)

Across 505 poses, the actual heels and forefeet stayed in contact without drifting. At the bottom on both sides, the loaded thigh was 9° from horizontal, the opposite knee was 10° from straight, and the loaded knee tracked within 2.6 mm of the planted foot's forward line. Chrome 158 and WebKit 27.2 at 390 CSS px checked the eight named phases, three cameras, looping, and the narration controls with a simulated local voice. The 294,680-byte GLB passed Khronos validation and compressed to 122,795 bytes at gzip level 6 with zlib-ng 2.2.4. [Animated demo](../../app/animations/side-lunge.glb) · [Geometry verifier](../../tools/motion/verify_side_lunge.py)

Cycling `oedb-177` shows steady seated pedaling on a utility bicycle. The bicycle stays centered and upright while both wheels turn. Side shows the full pedal path and the small bend at the bottom of the stroke. Front looks down the handlebars to show the knee paths and steady hips, and Three-quarter shows the two opposing pedal positions. The five-second loop has five complete turns at an illustrative pace. The exercise keeps its distance-and-duration logging. [Animated demo](../../app/animations/cycling.glb) · [Pinned cycling description](https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/177.yaml) · [Cycling Canada coaching workbook](https://cyclingbc.net/wp-content/uploads/2018/03/Cycling-BC_NCCP_Lets-Ride_v.2018.pdf#page=40) · [HSE Discover Cycling](https://assets.hse.ie/media/documents/discover-cycling.pdf#page=10)

Wall Sit shows both feet planted forward of the wall, a controlled slide down, a still hold and the return to standing. Front shows the spacing and direction of the knees. Side shows back contact with the wall and the depth of the hold. [Animated demo](../../app/animations/wall-sit.glb) · [Ohio University Wall Sit](https://www.ohio.edu/wellworks/movement-library#:~:text=Wall%20Sit%3A)

Dumbbell Goblet Squat shows both hands supporting a single vertical dumbbell close to the chest. The fingers cup the underside of the upper head and the thumbs follow its outer bevel. Front shows the knees following the toes. Side shows the hips and knees bending together and the soles staying planted. The verifier measures rendered support areas on both hands and soles and checks the steady grip and original 5.5-second motion. [Animated demo](../../app/animations/dumbbell-goblet-squat.glb) · [ACE Goblet Squat](https://www.acefitness.org/resources/everyone/exercise-library/362/goblet-squat/) · [NASM goblet squat](https://www.nasm.org/resource-center/exercise-library/goblet-squat)

Dumbbell Biceps Curl shows both arms curling together from a palms-forward setup. Front shows the elbow spacing and side shows the weights moving around steady elbows. Both views show the controlled return. [Animated demo](../../app/animations/dumbbell-biceps-curl.glb) · [Mayo Clinic biceps curl](https://www.mayoclinic.org/healthy-lifestyle/fitness/multimedia/biceps-curl/vid-20084675) · [Mayo Clinic bilateral example](https://cstud-prod-lwc.mayo.edu/wp-content/uploads/2019/10/mc2972.pdf#page=11)

Bird Dog shows the right arm and left leg reaching together, the return to hands and knees, and the same sequence on the other side. The weighted sleeves and trousers straighten as the arm and leg reach, while the other palm and knee stay supported. Overhead shows which limbs move together. Side shows the reach height and the level hips. The enlarged Three-quarter view shows the supporting palm and opposite knee touching the mat during both holds, with the reaching hand and shoe clear. [Animated demo](../../app/animations/bird-dog.glb) · [NASM Bird Dog](https://www.nasm.org/resource-center/exercise-library/bird-dog) · [ACE Bird Dog](https://www.acefitness.org/resources/everyone/exercise-library/14/bird-dog/)

The geometry verifier checks the start, middle and end of both holds against the actual mesh and mat. It finds the supporting hand and knee and the raised hand and foot from Three-quarter on both sides. The revised camera has at least 84.6 mm of raw framing margin, compared with 13.5 mm for the previously hidden angle. The export keeps the original mesh, sampled motion and cue data. Chrome at 320 CSS px and WebKit at 390 CSS px checked the scheduled Legs exercise at two sets of six, the nine phases, both holds in Three-quarter, and simulated local narration without changing the selected camera or paused phase. [Geometry verifier](../../tools/motion/verify_bird_dog.py)

Reverse Snow Angel illustrates the Bodyweight A starter's bilateral rep exercise. The 6.4-second loop starts in an overhead reach, lifts the upper chest slightly, sweeps both long arms toward the hips, then returns along the same path. Front shows the full arc and symmetry from overhead. Side shows the neutral head position, hand clearance and supported hips and legs, and Three-quarter shows the sweep with visible depth. [Animated demo](../../app/animations/reverse-snow-angel.glb) · [Pinned movement description](https://raw.githubusercontent.com/rfivesix/OpenExerciseDB/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/1215.yaml) · [Cornish Pirates coaching illustration](https://www.surfaction.co.uk/Pages/wellbeing/pdfs/back-workouts/Reverse-Snow-Angel-with-Sam-Rodman-from-Cornish-Pirates-RFC.pdf#page=1)

Dead Bug `oedb-2505` shows the full contralateral movement. From knees directly over hips and hands above the shoulders, the right arm reaches overhead as the left leg extends. Both return under control before the left arm and right leg repeat. The overhead Front view shows the paired limbs, Side shows hand and heel clearance above the mat and the steady lower back, and Three-quarter shows both. The eight-second loop has nine named phases. [Animated demo](../../app/animations/dead-bug.glb) · [NASM form guide](https://www.nasm.org/resource-center/exercise-library/dead-bug) · [Pinned exercise definition](https://github.com/rfivesix/OpenExerciseDB/blob/5bf2da6f4e050732fed21a1f452bae51e173a261/data/i18n/en/2505.yaml)

Forward Step-Down with Heel Tap shows the right foot supported by a 105 mm step and the opposite heel reaching the floor ahead. The six phases run for 6.2 seconds. An independent check of 373 exported poses verifies the planted foot, contact at the heel, clearance under the toes, and framing in all three views. [Animated demo](../../app/animations/forward-step-down-heel-tap.glb) · [Geometry verifier](../../tools/motion/verify_forward_step_down_heel_tap.py) · [Royal National Orthopaedic Hospital exercise pack](https://www.rnoh.nhs.uk/patients-and-visitors/patient-information-guides/functional-fitness-exercise-pack)

The authoring scripts run offline after acquiring the dependency. They need Python 3.11 and Blender 4.5.16 LTS. Use uv to install pinned `bpy` into an isolated environment. Pass `--blend path/to/exercise.blend` to open a generated rig, poses, and cameras in Blender. [Blender Python package](https://pypi.org/project/bpy/4.5.16/) · [Blender glTF export](https://docs.blender.org/manual/en/latest/addons/scene_gltf2.html)

```sh
uv run --no-project --python 3.11 tools/motion/build_pushup.py
python3 tools/motion/verify_pushup.py --camera-bounds tools/motion/camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_band_resisted_pushup.py
uv run --no-project --python 3.11 --with 'bpy==4.5.16' python tools/motion/verify_band_resisted_pushup.py --bounds-output tools/motion/band-resisted-push-up-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_hinge.py
python3 tools/motion/verify_hinge.py --camera-bounds tools/motion/hip-hinge-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_shoulder_press.py
python3 tools/motion/verify_shoulder_press.py --camera-bounds tools/motion/shoulder-press-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_heel_slide.py
python3 tools/motion/verify_heel_slide.py --camera-bounds tools/motion/heel-slide-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_glute_bridge.py
python3 tools/motion/verify_glute_bridge.py --camera-bounds tools/motion/glute-bridge-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_glute_bridge_march.py
python3 tools/motion/verify_glute_bridge_march.py --camera-bounds tools/motion/glute-bridge-march-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_barbell_hip_thrust.py
python3 tools/motion/verify_barbell_hip_thrust.py --camera-bounds tools/motion/barbell-hip-thrust-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_calf_raise.py
python3 tools/motion/verify_calf_raise.py --camera-bounds tools/motion/calf-raise-camera-bounds.json
python3 tools/motion/verify_single_leg_calf_raise.py --camera-bounds tools/motion/single-leg-calf-raise-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_chair_rise.py
python3 tools/motion/verify_chair_rise.py --camera-bounds tools/motion/chair-rise-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_band_row.py
python3 tools/motion/verify_band_row.py --camera-bounds tools/motion/band-row-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_dead_bug.py
python3 tools/motion/verify_dead_bug.py --camera-bounds tools/motion/dead-bug-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_hanging_knee_raise.py
python3 tools/motion/verify_hanging_knee_raise.py --camera-bounds tools/motion/hanging-knee-raise-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_hanging_leg_raise.py
python3 tools/motion/verify_hanging_leg_raise.py --camera-bounds tools/motion/hanging-leg-raise-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_lying_leg_raise.py
python3 tools/motion/verify_lying_leg_raise.py --camera-bounds tools/motion/lying-leg-raise-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_curl_up.py
python3 tools/motion/verify_curl_up.py --camera-bounds tools/motion/curl-up-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_kickstand_hinge.py
python3 tools/motion/verify_kickstand_hinge.py --camera-bounds tools/motion/kickstand-hinge-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_single_leg_romanian_deadlift.py
python3 tools/motion/verify_single_leg_romanian_deadlift.py --camera-bounds tools/motion/single-leg-romanian-deadlift-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_single_arm_row.py
python3 tools/motion/verify_single_arm_row.py --camera-bounds tools/motion/single-arm-row-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_glute_bridge_band.py
python3 tools/motion/verify_glute_bridge_band.py --camera-bounds tools/motion/glute-bridge-band-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_hip_abduction.py
python3 tools/motion/verify_hip_abduction.py --camera-bounds tools/motion/hip-abduction-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_quad_set.py
python3 tools/motion/verify_quad_set.py --camera-bounds tools/motion/quad-set-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_shoulder_blade_set.py
python3 tools/motion/verify_shoulder_blade_set.py --camera-bounds tools/motion/shoulder-blade-set-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_wall_pushup.py
python3 tools/motion/verify_wall_pushup.py --camera-bounds tools/motion/wall-pushup-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_supine_heel_slide.py
python3 tools/motion/verify_supine_heel_slide.py --camera-bounds tools/motion/supine-heel-slide-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_supine_march.py
python3 tools/motion/verify_supine_march.py --camera-bounds tools/motion/supine-march-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_hip_abduction_band.py
python3 tools/motion/verify_hip_abduction_band.py --camera-bounds tools/motion/hip-abduction-band-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_dumbbell_bench_press.py
python3 tools/motion/verify_dumbbell_bench_press.py --camera-bounds tools/motion/dumbbell-bench-press-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_flat_barbell_bench_press.py
python3 tools/motion/verify_flat_barbell_bench_press.py --camera-bounds tools/motion/flat-barbell-bench-press-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_dumbbell_floor_press.py
python3 tools/motion/verify_dumbbell_floor_press.py --camera-bounds tools/motion/dumbbell-floor-press-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_prone_ywt_raises.py
python3 tools/motion/verify_prone_ywt_raises.py --camera-bounds tools/motion/prone-ywt-raises-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_reverse_snow_angel.py
python3 tools/motion/verify_reverse_snow_angel.py --camera-bounds tools/motion/reverse-snow-angel-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_dumbbell_split_squat.py
python3 tools/motion/verify_dumbbell_split_squat.py --camera-bounds tools/motion/dumbbell-split-squat-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_band_pull_apart.py
python3 tools/motion/verify_band_pull_apart.py --camera-bounds tools/motion/band-pull-apart-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_pike_push_up.py
python3 tools/motion/verify_pike_push_up.py --camera-bounds tools/motion/pike-push-up-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_knee_push_up.py
python3 tools/motion/verify_knee_push_up.py --camera-bounds tools/motion/knee-push-up-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_incline_push_up.py
python3 tools/motion/verify_incline_push_up.py --camera-bounds tools/motion/incline-push-up-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_barbell_rdl.py
python3 tools/motion/verify_barbell_rdl.py --camera-bounds tools/motion/barbell-rdl-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_conventional_deadlift.py
python3 tools/motion/verify_conventional_deadlift.py --camera-bounds tools/motion/conventional-deadlift-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_kettlebell_swing.py
python3 tools/motion/verify_kettlebell_swing.py --camera-bounds tools/motion/kettlebell-swing-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_barbell_overhead_press.py
python3 tools/motion/verify_barbell_overhead_press.py --camera-bounds tools/motion/barbell-overhead-press-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_dumbbell_rdl.py
python3 tools/motion/verify_dumbbell_rdl.py --camera-bounds tools/motion/dumbbell-romanian-deadlift-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_dumbbell_lateral_raise.py
python3 tools/motion/verify_dumbbell_lateral_raise.py --camera-bounds tools/motion/dumbbell-lateral-raise-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_machine_chest_press.py
python3 tools/motion/verify_machine_chest_press.py --camera-bounds tools/motion/machine-chest-press-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_cable_lat_pulldown.py
python3 tools/motion/verify_cable_lat_pulldown.py --camera-bounds tools/motion/cable-lat-pulldown-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_cable_pallof_press.py
python3 tools/motion/verify_cable_pallof_press.py --camera-bounds tools/motion/cable-pallof-press-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_machine_leg_press.py
python3 tools/motion/verify_machine_leg_press.py --camera-bounds tools/motion/machine-leg-press-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_machine_seated_knee.py curl
uv run --no-project --python 3.11 tools/motion/build_machine_seated_knee.py extension
python3 tools/motion/verify_machine_seated_knee.py curl --camera-bounds tools/motion/machine-leg-curl-camera-bounds.json
python3 tools/motion/verify_machine_seated_knee.py extension --camera-bounds tools/motion/machine-leg-extension-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_machine_back_extension.py
python3 tools/motion/verify_machine_back_extension.py --camera-bounds tools/motion/machine-back-extension-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_standing_machine_calf_raise.py
python3 tools/motion/verify_standing_machine_calf_raise.py --camera-bounds tools/motion/standing-machine-calf-raise-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_seated_cable_row.py
python3 tools/motion/verify_seated_cable_row.py --camera-bounds tools/motion/seated-cable-row-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_single_arm_dumbbell_row.py
python3 tools/motion/verify_single_arm_dumbbell_row.py --camera-bounds tools/motion/single-arm-dumbbell-row-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_bent_over_two_dumbbell_row.py
python3 tools/motion/verify_bent_over_two_dumbbell_row.py --camera-bounds tools/motion/bent-over-two-dumbbell-row-camera-bounds.json
standing_demos=$(mktemp -d)
uv run --no-project --python 3.11 tools/motion/build_bodyweight_squat.py --output "$standing_demos/squat.glb"
uv run --no-project --python 3.11 tools/motion/build_band_terminal_knee_extension.py --output "$standing_demos/knee-extension.glb"
python3 tools/motion/assemble_band_terminal_knee_extension.py "$standing_demos/squat.glb" "$standing_demos/knee-extension.glb" app/animations/bodyweight-squat.glb
python3 tools/motion/verify_bodyweight_squat.py --camera-bounds tools/motion/bodyweight-squat-camera-bounds.json
python3 tools/motion/verify_band_terminal_knee_extension.py --camera-bounds tools/motion/band-terminal-knee-extension-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_pull_up.py
python3 tools/motion/verify_pull_up.py --camera-bounds tools/motion/pull-up-camera-bounds.json --grip-bounds tools/motion/pull-up-grip-bounds.json
uv run --no-project --python 3.11 tools/motion/build_band_assisted_pull_up.py
python3 tools/motion/verify_band_assisted_pull_up.py --camera-bounds tools/motion/band-assisted-pull-up-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_negative_pull_up.py
python3 tools/motion/verify_negative_pull_up.py --camera-bounds tools/motion/negative-pull-up-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_kneeling_band_lat_pulldown.py
python3 tools/motion/verify_kneeling_band_lat_pulldown.py --camera-bounds tools/motion/kneeling-band-lat-pulldown-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_low_platform_step_up.py
python3 tools/motion/verify_low_platform_step_up.py --camera-bounds tools/motion/low-platform-step-up-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_forward_step_down_heel_tap.py
python3 tools/motion/verify_forward_step_down_heel_tap.py --camera-bounds tools/motion/forward-step-down-heel-tap-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_single_leg_glute_bridge.py
python3 tools/motion/verify_single_leg_glute_bridge.py --camera-bounds tools/motion/single-leg-glute-bridge-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_scapular_pull_up.py
python3 tools/motion/verify_scapular_pull_up.py --camera-bounds tools/motion/scapular-pull-up-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_inverted_row.py
python3 tools/motion/verify_inverted_row.py --camera-bounds tools/motion/inverted-row-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_standing_anti_rotation_hold.py
python3 tools/motion/verify_standing_anti_rotation_hold.py --camera-bounds tools/motion/standing-anti-rotation-hold-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_forearm_plank.py
python3 tools/motion/verify_forearm_plank.py --camera-bounds tools/motion/forearm-plank-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_high_plank.py
python3 tools/motion/verify_high_plank.py --camera-bounds tools/motion/high-plank-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_side_plank.py
python3 tools/motion/verify_side_plank.py --camera-bounds tools/motion/side-plank-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_reverse_lunge.py
python3 tools/motion/verify_reverse_lunge.py --camera-bounds tools/motion/reverse-lunge-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_side_lunge.py
python3 tools/motion/verify_side_lunge.py --camera-bounds tools/motion/side-lunge-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_forward_lunge.py
python3 tools/motion/verify_alternating_forward_lunge.py --camera-bounds tools/motion/forward-lunge-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_wall_sit.py
python3 tools/motion/verify_wall_sit.py --camera-bounds tools/motion/wall-sit-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_dumbbell_goblet_squat.py
python3 tools/motion/verify_dumbbell_goblet_squat.py --camera-bounds tools/motion/dumbbell-goblet-squat-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_high_bar_back_squat.py
python3 tools/motion/verify_high_bar_back_squat.py --camera-bounds tools/motion/high-bar-back-squat-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_mountain_climbers.py
python3 tools/motion/verify_mountain_climbers.py --camera-bounds tools/motion/mountain-climbers-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_parallel_bar_dips.py
python3 tools/motion/verify_parallel_bar_dips.py --camera-bounds tools/motion/parallel-bar-dips-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_standard_skipping.py
python3 tools/motion/verify_standard_skipping.py --camera-bounds tools/motion/standard-skipping-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_dumbbell_biceps_curl.py
python3 tools/motion/verify_dumbbell_biceps_curl.py --camera-bounds tools/motion/dumbbell-biceps-curl-camera-bounds.json
uv run --no-project --python 3.11 tools/motion/build_bird_dog.py
python3 tools/motion/verify_bird_dog.py --camera-bounds tools/motion/bird-dog-camera-bounds.json
```

The standard-library verifiers decode the GLBs independently of the authoring scripts. They check animation timing, loop continuity, limb lengths, planted contact drift, and skinned floor clearance at every baked frame. The hinge verifier checks hip and knee travel and torso posture. The shoulder verifier checks the elbow angle, sampled palm surface clearance, and the stationary right arm and torso. The heel slide verifier checks the rear sole vertex, the straight slide path, and the stationary pelvis and left leg. The bridge verifier checks heel, forefoot, upper-back and head contact, the torso angle, and symmetrical knee tracking. The banded bridge adds checks for a closed mesh loop, clearance around both thighs, the two-second animation pause, and steady spacing at the knees and band. The calf-raise verifier checks the sole's ground contact, each shoe pivot, even heel travel, knee and torso alignment, and the fingertips' contact with the counter. The chair-rise verifier checks the planted heels and forefeet, pelvis contact with the seat, clearance at the seat edge, forward transfer before takeoff, and neutral knee and torso alignment. The band-row verifier traces the actual mesh from both grips to the fixed anchor and checks the elbow stop, still torso, and planted shoes. The dead-bug verifier checks the actual heel clearance, knee angles, motionless inactive side, and mat contacts in both halves of the loop. The short curl-up verifier checks the continuous skinned torso, the foot, pelvis and lower-torso contacts, the shoulder-blade lift, and the small angle between head and neck. The kickstand-hinge verifier checks the two distinct shoe contacts, square hips, smaller knee travel relative to hip travel, mirrored reps, and both steps. The single-arm row verifier traces the anchored band through both working grips and handovers and checks the stationary body and resting arm for each pull. Camera framing and contact checks sample between baked frames. The viewer pads those bounds to suit the screen shape.

The supported hip abduction verifier checks the fixed fingertips and counter, the planted heel and forefoot patches, toe direction, pelvic level and rotation, and the mirrored lift and return. It also checks that both feet settle before each weight transfer and that the moving leg clears the counter. The quad-set verifier checks the stationary rear sole and pelvis, the five-second still phase, and synchronized mesh deformation in the right thigh and towel. It compares mesh sections to check contact between the towel and the back of the knee throughout the loop.

The optional viewer downloads the local Three.js bundle and model after the user selects Detailed 3D. A single WebGL2 scene preserves the current pose across camera changes. The default demo stays available during loading and after graphics failure, and closing the preview releases graphics resources. Rebuild the viewer from its pinned npm lock. [Three.js WebGLRenderer](https://threejs.org/docs/pages/WebGLRenderer.html) · [esbuild](https://esbuild.github.io/api/)

```sh
npm --prefix tools/motion ci
npm --prefix tools/motion run build
```

The same-origin bundle and Three.js license notice are emitted under `app/animations/`. Installing or running the application through Docker uses the prebuilt viewer and requires no Node or Blender install.

The Detailed posters and the matching setup stills for the authored GIFs come from the corresponding GLB and the bundled viewer. The catalog capture script seeks to a fixed angle and phase in each movement, crops a 640 × 410 canvas, and encodes it with `cwebp -q 86`. Use the fallback capture below for the matching setup stills. Use Chrome 158, Playwright 1.65.2, and cwebp 1.6.0 when comparing fresh renders. GPU and browser versions can affect rendered bytes. With cwebp on the PATH, use a temporary directory to compare fresh renders with `app/exercise-demos`. [Playwright browser setup](https://playwright.dev/docs/browsers)

```sh
poster_tools=$(mktemp -d)
npm install --prefix "$poster_tools" --save-exact playwright@1.65.2
"$poster_tools/node_modules/.bin/playwright" install chromium
node tools/motion/capture-catalog-posters.mjs "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/rendered"
```

Capture the push-up at setup, bottom and mid-press in both production views. The final optional argument selects an installed Chromium executable.

```sh
node tools/motion/capture-catalog-posters.mjs --pushup-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/pushup"
node tools/motion/capture-catalog-posters.mjs --band-resisted-pushup-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/band-pushup"
node tools/motion/capture-catalog-posters.mjs --poster=band-resisted-push-up "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/band-pushup-setup"
```

Capture the right shoulder inward press at setup, hold and release at a 320 CSS-pixel viewport in both views.

```sh
node tools/motion/capture-catalog-posters.mjs --shoulder-press-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/shoulder"
```

Capture the right heel slide at setup, at the turn and during the return in the overhead and right-side views.

```sh
node tools/motion/capture-catalog-posters.mjs --heel-slide-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/heel-slide"
```

Capture the bodyweight squat in Front and Side at setup, bottom and during the rise at a 320 CSS-pixel viewport.

```sh
node tools/motion/capture-catalog-posters.mjs --squat-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/squat"
```

Capture the backward step and bottom for both leads of Alternating Reverse Lunges in Front and Side.

```sh
node tools/motion/capture-catalog-posters.mjs --reverse-lunge-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/lunge"
```

Build Cycling and verify the pedal, saddle, grip, and camera geometry. Capture the three coaching phases in Side, Front, and Three-quarter. The fallback shows the forward pedal stroke at 1.20 seconds from Three-quarter.

```sh
uv run --no-project --python 3.11 tools/motion/build_cycling.py
python3 tools/motion/verify_cycling.py --camera-bounds tools/motion/cycling-camera-bounds.json
node tools/motion/capture-catalog-posters.mjs --cycling-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/cycling-phases"
node tools/motion/capture-catalog-posters.mjs --poster=cycling "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/cycling"
```

Render the stationary Side Lunge in Front, Side, and Three-quarter. The fallback shows the left hold from Front at 2.05 seconds.

```sh
node tools/motion/capture-catalog-posters.mjs --side-lunge-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/side-lunge-phases"
node tools/motion/capture-catalog-posters.mjs --poster=side-lunge "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/side-lunge"
```

Render the Barbell Hip Thrust in Side, Foot end and Three-quarter. The fallback shows the top hold from Three-quarter at 2.25 seconds.

```sh
node tools/motion/capture-catalog-posters.mjs --barbell-hip-thrust-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/barbell-hip-thrust-phases"
node tools/motion/capture-catalog-posters.mjs --poster=barbell-hip-thrust "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/barbell-hip-thrust"
```

Render the High-Bar Back Squat in Side, Front and rear Three-quarter. The fallback shows the bottom hold from Three-quarter at 2.31 seconds.

```sh
node tools/motion/capture-catalog-posters.mjs --high-bar-back-squat-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/high-bar-back-squat-phases"
node tools/motion/capture-catalog-posters.mjs --poster=high-bar-back-squat "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/high-bar-back-squat"
```

Render Mountain Climbers in Side, Elevated Front and Three-quarter. The fallback shows the first right-knee drive from Three-quarter at 0.92 seconds.

```sh
node tools/motion/capture-catalog-posters.mjs --mountain-climbers-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/mountain-climbers-phases"
node tools/motion/capture-catalog-posters.mjs --poster=mountain-climbers "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/mountain-climbers"
```

Render the fixed parallel-bar Dips from Side, Front and Three-quarter. The fallback shows the hold near elbow height from Three-quarter at 2.22 seconds.

```sh
node tools/motion/capture-catalog-posters.mjs --parallel-bar-dips-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/parallel-bar-dips-phases"
node tools/motion/capture-catalog-posters.mjs --poster=parallel-bar-dips "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/parallel-bar-dips"
```

Render the two-foot Skipping - Standard from Side, Front and Three-quarter. The fallback shows the cable passing beneath the shoes from Three-quarter at 0.375 seconds.

```sh
node tools/motion/capture-catalog-posters.mjs --standard-skipping-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/standard-skipping-phases"
node tools/motion/capture-catalog-posters.mjs --poster=standard-skipping "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/standard-skipping"
```

Render the bodyweight Single-Leg Romanian Deadlift from Front, Side and Three-quarter. The fallback shows the right-leg hinge hold from Three-quarter at 2.60 seconds.

```sh
node tools/motion/capture-catalog-posters.mjs --single-leg-romanian-deadlift-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/single-leg-romanian-deadlift-phases"
node tools/motion/capture-catalog-posters.mjs --poster=single-leg-romanian-deadlift "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/single-leg-romanian-deadlift"
```

Render the alternating Forward Lunge in Side, Front, and Three-quarter. The fallback shows the Three-quarter view of the right-leg pause at 2.10 seconds.

```sh
node tools/motion/capture-catalog-posters.mjs --forward-lunge-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/forward-lunge-phases"
node tools/motion/capture-catalog-posters.mjs --poster=forward-lunge "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/forward-lunge"
```

Capture the side plank at setup, hold and during lowering in Three-quarter and Side.

```sh
node tools/motion/capture-catalog-posters.mjs --side-plank-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/side-plank"
```

Capture setup, the two-second hold and lowering for the bilateral bridges in Overhead and Side. The single-leg capture also includes Raise and the Three-quarter view.

```sh
node tools/motion/capture-catalog-posters.mjs --bodyweight-bridge-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/bridge"
node tools/motion/capture-catalog-posters.mjs --banded-bridge-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/banded-bridge"
node tools/motion/capture-catalog-posters.mjs --single-leg-glute-bridge-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/single-leg-bridge"
```

Capture both bent-knee march holds and the two-foot transfer from Overhead, Side and Three-quarter. The fallback shows the right hold from Three-quarter at 3.05 seconds.

```sh
node tools/motion/capture-catalog-posters.mjs --glute-bridge-march-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/glute-bridge-march-phases"
node tools/motion/capture-catalog-posters.mjs --poster=glute-bridge-march "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/glute-bridge-march"
```

Render the bodyweight hinge's setup, hold, and return plus both kickstand leads and the foot switch at phone width.

```bash
node tools/motion/capture-catalog-posters.mjs --hip-hinge-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/hinge"
node tools/motion/capture-catalog-posters.mjs --kickstand-hinge-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/kickstand"
```

Render the two-leg calf raise and chair rise in both views at phone width. The chosen phases show the heel lift, the counter touch, the shift forward from the seat, and the three-second descent.

```sh
node tools/motion/capture-catalog-posters.mjs --calf-raise-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/calf"
node tools/motion/capture-catalog-posters.mjs --chair-rise-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/chair"
```

Render the floor single-leg calf raise phases in Front, Side and Three-quarter. The standalone poster captures the left heel raised and the right foot clear of the floor from Three-quarter. Both the single- and two-leg floor clips use the same GLB.

```sh
node tools/motion/capture-catalog-posters.mjs --single-leg-calf-raise-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/single-leg-calf-raise-phases"
node tools/motion/capture-catalog-posters.mjs --poster=single-leg-calf-raise "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/single-leg-calf-raise"
node tools/motion/capture-catalog-posters.mjs --poster=band-terminal-knee-extension "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/band-terminal-knee-extension"
```

Render the Band-Assisted Pull-Up phases in all three views. The default still uses Front at the top of the pull, with both hands and the loop visible.

```sh
node tools/motion/capture-catalog-posters.mjs --band-assisted-pull-up-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/band-assisted-pull-up-phases"
node tools/motion/capture-catalog-posters.mjs --poster=band-assisted-pull-up "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/band-assisted-pull-up"
```

Render all five machine calf raise phases in Front, Side and Three-quarter. The standard poster recipe uses Front during the hold.

```sh
node tools/motion/capture-catalog-posters.mjs --standing-machine-calf-raise-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/standing-machine-calf-raise"
```

Render the anchored-band rows at phone width. Use Three-quarter for the short-range row to see both grip paths. Use Front for both handovers in the single-arm row and the matching side view for each pull.

```sh
node tools/motion/capture-catalog-posters.mjs --low-band-row-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/low-band-row"
node tools/motion/capture-catalog-posters.mjs --single-arm-band-row-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/single-arm-band-row"
```

#### Band row fallback

The online Single-arm Band Row GIF comes from the same Detailed model and fixed cameras. The two profiles show the stance and pulling arm. A closer Front crop shows the shared handle during both handovers. The capture produces 150 frames at 80 ms each and loops continuously. The bulk Python raster generator keeps the authored GIF and still.

Use the poster tools above, Chrome 158 and FFmpeg 9.0.2 to regenerate and check the GIF from the repository root. Browser rendering can vary across hosts. The authoring Mac reproduced the shipped GIF byte for byte.

```sh
node tools/motion/capture-single-arm-row-gif.mjs "$poster_tools/node_modules/playwright/index.mjs" app/exercise-demos/single-arm-band-row.gif
python3 -m unittest discover -s tests -p test_fallback_motion_gif.py -v
```

Render the Single-Arm Dumbbell Row at phone width in Three-quarter, Side, and Front through setup, pulling, hold, and lowering.

```sh
node tools/motion/capture-catalog-posters.mjs --single-arm-dumbbell-row-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/single-arm-dumbbell-row"
```

Render the Bent Over Two-Dumbbell Row from all three angles across its four phases. The Three-quarter Hold frame is the app poster.

```sh
node tools/motion/capture-catalog-posters.mjs --bent-over-two-dumbbell-row-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/bent-over-two-dumbbell-row"
```

Render the Kneeling Band Lat Pulldown in Front, Side, and Three-quarter across all five phases. The Three-quarter Pause is the app poster.

```sh
node tools/motion/capture-catalog-posters.mjs --kneeling-band-lat-pulldown-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/kneeling-band-lat-pulldown"
```

Render the Low Platform Step-Up from all three angles across its four phases. The Three-quarter Balance frame is the app poster.

```sh
node tools/motion/capture-catalog-posters.mjs --low-platform-step-up-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/low-platform-step-up"
```

Render the Seated Cable Row in Three-quarter, Side, and Front at phone width, with frames for setup, pull, hold, and return.

```sh
node tools/motion/capture-catalog-posters.mjs --seated-cable-row-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/seated-cable-row"
```

Render the Dumbbell Bench Press at phone width in Overhead and Side, with frames for setup, lowering, bottom, and pressing.

```sh
node tools/motion/capture-catalog-posters.mjs --dumbbell-bench-press-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/dumbbell-bench-press"
```

Render the Flat Barbell Bench Press phases in Three-quarter, Side, and Overhead. The poster uses the Three-quarter view at 2.2 seconds, captured at 640 × 410 and encoded with `cwebp -q 86`.

```sh
node tools/motion/capture-catalog-posters.mjs --flat-barbell-bench-press-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/flat-barbell-bench-press"
```

Render the Pike Push-Up in Front, Side and Three-quarter with frames for setup, lowering, bottom, pressing and reset. The fallback shows the head and hands from Three-quarter at 2.30 seconds. Render Knee Push-Up and Incline Push-Up in Front and Side.

```bash
node tools/motion/capture-catalog-posters.mjs --pike-push-up-phases /path/to/playwright/index.mjs /tmp/fitness-pike-angles
node tools/motion/capture-catalog-posters.mjs --knee-push-up-phases /path/to/playwright/index.mjs /tmp/fitness-knee-push-up-angles
node tools/motion/capture-catalog-posters.mjs --incline-push-up-phases /path/to/playwright/index.mjs /tmp/fitness-incline-push-up-angles
```

Render the Band Pull-Apart at phone width in Front and Side, with frames for setup, opening, the hold and return.

```bash
node tools/motion/capture-catalog-posters.mjs --band-pull-apart-phases /path/to/playwright/index.mjs /tmp/fitness-pull-apart-angles
```

Render the Dumbbell Split Squat at phone width in Front and Side, with frames for setup, lowering, bottom and rising.

```bash
node tools/motion/capture-catalog-posters.mjs --dumbbell-split-squat-phases /path/to/playwright/index.mjs /tmp/fitness-split-squat-angles
```

Render the Prone Y-W-T Raises at phone width in Overhead and Side, with separate frames for the three letter positions.

```bash
node tools/motion/capture-catalog-posters.mjs --prone-ywt-phases /path/to/playwright/index.mjs /tmp/fitness-ywt-angles
```

Render the four Reverse Snow Angel phases from all three angles. Its catalog poster uses the Front sweep frame at 1.60 seconds.

```sh
node tools/motion/capture-catalog-posters.mjs --reverse-snow-angel-phases /path/to/playwright/index.mjs /tmp/fitness-snow-angel-angles
```

Render the Dumbbell Floor Press at phone width in Overhead and Side, with frames for setup, lowering, the pause on the mat, and pressing.

```sh
node tools/motion/capture-catalog-posters.mjs --dumbbell-floor-press-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/dumbbell-floor-press"
```

Render the Barbell Romanian Deadlift at phone width in Front and Side, with frames for setup, hinge, bottom, and return.

```sh
node tools/motion/capture-catalog-posters.mjs --barbell-rdl-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/barbell-rdl"
```

Render the Conventional Deadlift from Front, Side, and Three-quarter. The fallback shows the plates on the floor at setup from Three-quarter.

```sh
node tools/motion/capture-catalog-posters.mjs --conventional-deadlift-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/conventional-deadlift-phases"
node tools/motion/capture-catalog-posters.mjs --poster=conventional-deadlift "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/conventional-deadlift"
```

Render the two-handed Kettlebell Swing from Front, Side, and Three-quarter. The fallback shows the first chest-height float from Three-quarter.

```sh
node tools/motion/capture-catalog-posters.mjs --kettlebell-swing-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/kettlebell-swing-phases"
node tools/motion/capture-catalog-posters.mjs --poster=kettlebell-swing "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/kettlebell-swing"
```

Render the Overhead Press from Front, Side, and Three-quarter. The fallback shows the overhead hold from Three-quarter.

```sh
node tools/motion/capture-catalog-posters.mjs --barbell-overhead-press-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/barbell-overhead-press-phases"
node tools/motion/capture-catalog-posters.mjs --poster=barbell-overhead-press "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/barbell-overhead-press"
```

Render the Dumbbell Romanian Deadlift with all five phases in Front, Side, and Three-quarter. The Three-quarter bottom frame is the fallback poster.

```sh
node tools/motion/capture-catalog-posters.mjs --dumbbell-rdl-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/dumbbell-rdl"
```

Render the five Dumbbell Lateral Raise phases from Front, Side and Three-quarter. The standard catalog capture uses Front at the top for the fallback poster.

```sh
node tools/motion/capture-catalog-posters.mjs --dumbbell-lateral-raise-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/dumbbell-lateral-raise"
```

Render Chest Press from Front, Side and Three-quarter through the five phases. The Three-quarter hold is the fallback poster.

```sh
node tools/motion/capture-catalog-posters.mjs --machine-chest-press-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/machine-chest-press"
node tools/motion/capture-catalog-posters.mjs --cable-lat-pulldown-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/cable-lat-pulldown"
node tools/motion/capture-catalog-posters.mjs --cable-pallof-press-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/cable-pallof-press"
```

Render the five Leg Press phases from Front, Side and Three-quarter. The Three-quarter top frame is the fallback poster.

```sh
node tools/motion/capture-catalog-posters.mjs --machine-leg-press-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/machine-leg-press"
```

Render the five phases for each seated knee machine mode from Front, Side and Three-quarter. The Three-quarter top frames are the fallback posters.

```sh
node tools/motion/capture-catalog-posters.mjs --machine-leg-curl-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/machine-leg-curl"
node tools/motion/capture-catalog-posters.mjs --machine-leg-extension-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/machine-leg-extension"
```

Render the five Machine Back Extension phases from Side, Front and Three-quarter. The Three-quarter bottom frame is the fallback poster.

```sh
node tools/motion/capture-catalog-posters.mjs --machine-back-extension-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/machine-back-extension"
```

Render the Dumbbell Goblet Squat at phone width in Front and Side, with frames for setup, lowering, bottom, and standing up.

```sh
node tools/motion/capture-catalog-posters.mjs --dumbbell-goblet-squat-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/goblet-squat"
```

Render the Dead Bug setup and both heel hovers, plus the Curl-Up setup, shoulder lift and lowering. Both commands capture the Overhead and Side views at phone width.

```sh
node tools/motion/capture-catalog-posters.mjs --dead-bug-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/dead-bug"
node tools/motion/capture-catalog-posters.mjs --curl-up-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/curl-up"
```

Render setup and both lifts for the two sideways leg demos in Front and Side at phone width.

```sh
node tools/motion/capture-catalog-posters.mjs --side-lift-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/side-lift"
node tools/motion/capture-catalog-posters.mjs --banded-side-lift-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/banded-side-lift"
```

Render Forearm Plank setup, hold and lowering in Overhead and Side.

```sh
node tools/motion/capture-catalog-posters.mjs --forearm-plank-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/forearm-plank"
```

Render the High Plank phases in all three views. The standalone poster captures the held position from Side.

```sh
node tools/motion/capture-catalog-posters.mjs --high-plank-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/high-plank-phases"
node tools/motion/capture-catalog-posters.mjs --poster=high-plank "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/high-plank"
```

Render the Forward Step-Down in all three views and capture the Three-quarter heel tap for its poster.

```sh
node tools/motion/capture-catalog-posters.mjs --forward-step-down-heel-tap-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/forward-step-down-phases"
node tools/motion/capture-catalog-posters.mjs --poster=forward-step-down-heel-tap "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/forward-step-down"
```

Rebuild Bird Dog and compare the entire GLB and measured bounds before capturing the right and left holds from all three views at phone width.

```sh
bird_dog_check=$(mktemp -d)
uv run --no-project --python 3.11 tools/motion/build_bird_dog.py --output "$bird_dog_check/bird-dog.glb"
cmp app/animations/bird-dog.glb "$bird_dog_check/bird-dog.glb"
python3 tools/motion/verify_bird_dog.py "$bird_dog_check/bird-dog.glb" --camera-bounds "$bird_dog_check/bounds.json"
cmp tools/motion/bird-dog-camera-bounds.json "$bird_dog_check/bounds.json"
node tools/motion/capture-catalog-posters.mjs --bird-dog-phases "$poster_tools/node_modules/playwright/index.mjs" "$bird_dog_check/holds"
```

Render the Shoulder Blade Set and Shallow Wall Push-Up at phone width. Both commands capture the Rear and Side views.

```sh
node tools/motion/capture-catalog-posters.mjs --scapular-set-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/scapular-set"
node tools/motion/capture-catalog-posters.mjs --wall-pushup-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/wall-pushup"
```

#### GIF fallbacks from authored 3D

The Shallow Wall Push-Up and Bodyweight Hip Hinge GIFs use the authored Detailed model, phase labels and a fixed Side view. Each loop has 80 frames at 50 ms per frame. The bulk Python raster generator keeps these captures and the authored stills used for reduced motion and initial offline display.

The Regular Floor Push-Up GIF uses the full Side view to show the torso and hips moving together between planted palms and forefeet. A synchronized Foot end inset shows the hand spacing and elbow path. The four-second loop pauses at the bottom, presses up and returns to the same setup shown in the reduced-motion still.

The Kickstand Hip Hinge GIF shows both leads and both changes of stance in the authored 12-second loop. Front shows the separate foot tracks and how the feet step through a brief two-foot stance. Side shows the hip travel, planted lead foot and raised rear heel. The reduced-motion still shows the initial right-lead setup from the same views.

The Glute Bridge and its light-loop variant pair the authored Overhead and Side views. Side shows the hip movement and the planted heels and forefeet. Overhead shows knee alignment and band position. The 5.6-second bodyweight and 6-second banded GIFs each show a two-second hold. Their setup stills use the same two views.

The Two-leg Calf Raise GIF pairs the full-height authored Front and Side views. Front shows both heel paths and the counter hand. Side shows the forefoot contact and ankle motion. The four-second GIF runs at 20 fps and shares its starting pose with the reduced-motion still.

The Lying Alternating Heel Slide and Lying Alternating March show their authored Overhead and Side views in sync. Overhead separates the two leg paths. Side shows how the sliding heel stays on the mat and how the marching foot lifts level while the other foot stays planted. Each eight-second loop includes both sides, the handoff and the return to setup. The capture also writes each reduced-motion WebP from that same bent-knee setup.

The Right Heel Slide fallback starts with both legs extended. The Overhead view identifies the coral-marked right leg and shows the left leg staying still. The right Side view shows the working knee bend and the heel sliding along the mat. The four-second GIF and the reduced-motion setup still use the same two views of the authored model.

The Right Quad Hold fallback shows the authored Overhead and right Side together. The Side framing includes the heel, towel, upper back and head. The eight-second loop has a five-second hold and a matching setup still. The interactive Standard animation uses the same phase names and timing as Detailed so the selected position carries across the two renderers.

The Right Shoulder Inward Press fallback uses the authored Front view. The supporting left hand approaches the steady right palm, and the viewer draws both directions of pressure during the five-second hold. The arrows clear as the hand moves away. The Shoulder Blade Set fallback uses the full Rear view so the movement of both shoulder blades is visible along the shirt seams. The loops last 7.3 and 8 seconds respectively. Each reduced-motion still shows the setup from the same view as its GIF.

The eight-second Arms-down Dead Bug uses the full Side view to show each bent leg lowering while the other leg, arms, and pelvis stay still. The moving heel stops above the mat before returning. The four-second Short Curl-up uses a full Side view so the shoulder lift, planted soles, and lower back contact are visible together. Their reduced-motion stills show the authored starting positions.

Both Supported Sideways Leg Lift variants use the authored Front view. Each ten-second loop shows the transfer onto a planted foot, a short sideways lift, a controlled return and the switch to the other side. The GIFs keep the counter and both feet in frame. A matching Front setup still accompanies each GIF.

Run the capture from the repository root with the same Playwright tools, Chrome 158 and FFmpeg 9.0.2 as the band row capture. Use cwebp 1.6.0 for the matching setup stills. The script serves the compiled viewer and selected GLB locally and prints their hashes with the resulting asset hashes. Browser rendering can vary across hosts.

```sh
node tools/motion/capture-fallback-gif.mjs shallow-wall-push-up "$poster_tools/node_modules/playwright/index.mjs" app/exercise-demos/shallow-wall-push-up.gif
node tools/motion/capture-fallback-gif.mjs floor-push-up "$poster_tools/node_modules/playwright/index.mjs" app/exercise-demos/floor-push-up.gif
node tools/motion/capture-fallback-gif.mjs hip-hinge "$poster_tools/node_modules/playwright/index.mjs" app/exercise-demos/hip-hinge.gif
node tools/motion/capture-fallback-gif.mjs kickstand-hip-hinge "$poster_tools/node_modules/playwright/index.mjs" app/exercise-demos/kickstand-hip-hinge.gif
node tools/motion/capture-fallback-gif.mjs double-leg-calf-raise "$poster_tools/node_modules/playwright/index.mjs" app/exercise-demos/double-leg-calf-raise.gif
node tools/motion/capture-fallback-gif.mjs glute-bridge "$poster_tools/node_modules/playwright/index.mjs" app/exercise-demos/glute-bridge.gif
node tools/motion/capture-fallback-gif.mjs glute-bridge-band "$poster_tools/node_modules/playwright/index.mjs" app/exercise-demos/glute-bridge-band.gif
node tools/motion/capture-fallback-gif.mjs supine-heel-slide "$poster_tools/node_modules/playwright/index.mjs" app/exercise-demos/supine-heel-slide.gif
node tools/motion/capture-fallback-gif.mjs supine-march "$poster_tools/node_modules/playwright/index.mjs" app/exercise-demos/supine-march.gif
node tools/motion/capture-fallback-gif.mjs knee-warmup-slide "$poster_tools/node_modules/playwright/index.mjs" app/exercise-demos/knee-warmup-slide.gif
node tools/motion/capture-fallback-gif.mjs quad-set "$poster_tools/node_modules/playwright/index.mjs" app/exercise-demos/quad-set.gif
node tools/motion/capture-fallback-gif.mjs shoulder-internal-rotation-hold "$poster_tools/node_modules/playwright/index.mjs" app/exercise-demos/shoulder-internal-rotation-hold.gif
node tools/motion/capture-fallback-gif.mjs shoulder-blade-set "$poster_tools/node_modules/playwright/index.mjs" app/exercise-demos/shoulder-blade-set.gif
node tools/motion/capture-fallback-gif.mjs arms-down-dead-bug "$poster_tools/node_modules/playwright/index.mjs" app/exercise-demos/arms-down-dead-bug.gif
node tools/motion/capture-fallback-gif.mjs short-curl-up "$poster_tools/node_modules/playwright/index.mjs" app/exercise-demos/short-curl-up.gif
node tools/motion/capture-fallback-gif.mjs supported-hip-abduction "$poster_tools/node_modules/playwright/index.mjs" app/exercise-demos/supported-hip-abduction.gif
node tools/motion/capture-fallback-gif.mjs supported-hip-abduction-band "$poster_tools/node_modules/playwright/index.mjs" app/exercise-demos/supported-hip-abduction-band.gif
python3 -m unittest discover -s tests -p test_fallback_motion_gif.py -v
```

Capture the pull-up at the hang, top and lowering phases at a 320 CSS-pixel viewport. Run both commands to compare the standard framing with the grip close-up.

```sh
node tools/motion/capture-catalog-posters.mjs --pull-up-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/pull-up"
node tools/motion/capture-catalog-posters.mjs --pull-up-grip-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/pull-up-grip"
```

Render Scapular Pull-Ups at phone width with the closer Rear view and the full-length Side and Front views.

```sh
node tools/motion/capture-catalog-posters.mjs --scapular-pull-up-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/scapular-pull-up"
```

Render the Inverted Row at phone width in Overhead and Side, with frames for setup, pulling, top hold, and lowering.

```sh
node tools/motion/capture-catalog-posters.mjs --inverted-row-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/inverted-row"
```

Render the Standing Anti Rotation Hold at phone width in Front and Side through setup, reach, hold, and return.

```sh
node tools/motion/capture-catalog-posters.mjs --standing-anti-rotation-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/standing-anti-rotation"
```

Render the 5.2-second Hanging Knee Raise in Front, Side, and Three-quarter. The fallback shows the Three-quarter view of the hold at 2.25 seconds.

```sh
node tools/motion/capture-catalog-posters.mjs --hanging-knee-raise-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/hanging-knee-raise-phases"
node tools/motion/capture-catalog-posters.mjs --poster=hanging-knee-raise "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/hanging-knee-raise"
```

Render the five Lying Leg Raise phases in Side, Foot end, and Overhead. Its catalog poster uses the Side hold at 2.00 seconds.

```sh
node tools/motion/capture-catalog-posters.mjs --lying-leg-raise-phases "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/lying-leg-raise-phases"
node tools/motion/capture-catalog-posters.mjs --poster=lying-leg-raise "$poster_tools/node_modules/playwright/index.mjs" "$poster_tools/lying-leg-raise"
```

From the repo root, verify that the viewer and license notice match the pinned build and validate every shipped GLB. The same checks run in CI. [Khronos glTF Validator](https://github.com/KhronosGroup/glTF-Validator)

```sh
npm --prefix tools/motion ci
npm --prefix tools/motion run build -- --check
npm --prefix tools/motion run validate
```
