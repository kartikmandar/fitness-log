"use strict";

(() => {
  const transcripts = Object.freeze({
    "chair-sit-to-stand": "Sit near the front of a stable high chair. Plant both feet and stand using your legs, without pushing off with your arms. Take three seconds to sit back down. A slow descent keeps the movement controlled.",
    "glute-bridge": "Lie on your back with knees bent, feet flat, and arms relaxed. Lift your hips a short way without arching your lower back. Pause for two seconds, then lower slowly.",
    "glute-bridge-band": "Place a light loop above both knees. Keep your feet flat and your knees pointing the same way as your toes. Lift your hips slightly, pause for two seconds, then lower with control.",
    "oedb-1203": "Start with your left foot flat on the floor and touch a stable counter lightly for balance. Lift your right foot clear and keep your standing knee nearly straight. Rise onto the ball of your left foot and pause briefly. Lower slowly until your heel returns to the floor. Repeat on the other side.",
    "oedb-2494": "The right leg is shown. Face a fixed anchor at knee height and place the band against the back of your thigh just above the knee. Stand with your right foot forward and flat, and that knee slightly bent. Press the heel down as you straighten the knee. Keep your hips level and your torso upright. Let the knee bend again slowly as you return to the starting position.",
    "double-leg-calf-raise": "Stand on both feet and touch the counter with your left fingertips for balance. Rise onto the balls of your feet, pause at the top, then lower your heels slowly. Keep your weight even.",
    "oedb-622": "Set the machine pads on your shoulders and place the balls of both feet on the platform with your heels clear. Hold the handles, stand tall, and keep a slight bend in your knees. Lift both heels evenly, pause at the top, and lower them slowly to the starting position.",
    "hip-hinge": "Plant both feet and soften your knees. Send your hips straight back, as if reaching toward a wall behind you. Keep your back steady and your arms relaxed. Stand tall smoothly.",
    "kickstand-hip-hinge": "Take a small step back and rest those toes lightly on the floor. Keep most of your weight on the front foot. Send your hips back with your back steady. Stand tall, then switch sides.",
    "supported-hip-abduction": "Touch a stable counter with your left hand. Shift your weight onto one foot, then lift the other leg a short way sideways. Keep your hips level and your toes facing forward. Lower slowly and set both feet flat before switching sides.",
    "supported-hip-abduction-band": "Place a light loop above both knees and touch a stable counter with your left hand. Shift onto one foot, then lift the other leg a short way sideways. Keep your hips level and your toes forward. Lower slowly and set both feet flat before switching sides.",
    "supine-heel-slide": "Lie on your back with both knees bent. Exhale as you slide one heel away along the mat. Keep your pelvis still and your other foot planted. Bring the heel back before switching sides.",
    "supine-march": "Lie on your back with both knees bent and your feet flat. Lift one whole foot a little from the hip. Keep that knee bent, your other foot flat, and your pelvis still. Put your whole foot back on the mat before switching sides.",
    "arms-down-dead-bug": "Rest your head and arms on the mat with both knees bent above your hips. Exhale and lower one heel toward the mat. Keep the other leg still and stop before your lower back arches. Bring your knee back above your hip before switching sides.",
    "oedb-2505": "Lie on your back with your hands pointing up and your knees bent directly over your hips. Brace gently so your lower back stays against the mat. Reach your right arm overhead and extend your left leg at the same time. Stop before your back arches. Bring both limbs back slowly, then repeat with your left arm and right leg.",
    "oedb-376": "Lie on your back with your arms resting beside you and your legs together. Gently brace your abdomen. Lift both legs with your knees nearly straight and your pelvis steady. Pause, then lower slowly. Stop before your lower back arches, and keep breathing as you repeat.",
    "short-curl-up": "Lie with your knees bent, feet flat, and arms relaxed. Exhale and draw your ribs toward your pelvis, lifting your shoulder blades just a little. Keep your lower back supported and your neck relaxed. Lower your shoulders and head slowly.",
    "oedb-978": "Grip a fixed bar with your palms facing away. Hang with both arms long and let your legs settle. Bend and lift both knees together, then curl your pelvis up toward your ribs. Pause briefly, then lower slowly until your legs are long again. Let your body settle before the next raise.",
    "oedb-283": "Grip a fixed bar with your palms facing away. Let both legs come to a full stop. Keep your arms long and lift both legs together with your knees nearly straight. Pause when your legs are about level with your hips, then lower slowly and settle back into a still hang.",
    "oedb-1772": "Lie back with your palms on the mat and your knees bent at right angles above your hips. Exhale and curl your pelvis toward your ribs. Keep the bend in your knees and rest your head and upper back on the mat. Pause briefly, then inhale and lower slowly until your knees are over your hips again.",
    "oedb-2510": "Lie on your back with your legs straight and together and your arms reaching past your ears. Gently tuck your pelvis to press your lower back into the mat. Lift your shoulder blades and heels slightly. Keep your low back down and breathe steadily as you hold, then lower slowly.",
    "oedb-1573": "Kneel on a pad with your knees hip-width apart and wrap both hands around the wheel handles. Brace your middle and tuck your pelvis slightly. Let your hips and shoulders travel forward as the wheel rolls straight ahead. Keep your arms long and stop where your lower back stays steady. Pull the wheel back slowly to where you started.",
    "shallow-wall-push-up": "Stand close to a solid wall, palms at chest height. Keep your body in one line and angle your elbows down. Bend your elbows slightly, then press away smoothly.",
    "floor-push-up": "Plant both palms near shoulder width and set your toes on the floor. Keep your body in one line and angle your elbows back. Lower to your usual comfortable depth, then press up smoothly.",
    "fitnesslog-band-resisted-push-up": "Place the middle of a long band across your upper back, below your neck. Pin one end under each palm. Keep your head, shoulders, hips, and ankles in one line. Bend your elbows to lower smoothly, then press up together through both hands. Keep the band secured under your palms throughout.",
    "oedb-1218": "Set your knees on the mat and your palms just wider than your shoulders. Keep a straight line from your knees through your hips to your shoulders. Look down as your elbows bend back and slightly out. Lower your chest and hips together to a depth you can control, then press evenly through both palms to return.",
    "oedb-1111": "Set both palms on a stable bench, a little wider than your shoulders. Step back onto the balls of your feet and keep a straight line from your heels through your hips to your head. Let your elbows bend diagonally back as your chest approaches the bench. Pause just above it, then press evenly through both palms and keep your feet in place.",
    "fitnesslog-negative-pull-up": "Use a stable platform to start with your chin just above the bar and an overhand grip just outside your shoulders. Take your weight into both hands and bring your feet clear before lowering. Let your elbows open slowly while your neck and legs stay steady. Finish with straight arms and use the platform to set up the next rep.",
    "oedb-595": "Hold the handles just in front of your hips with your elbows near your sides. Turn the rope forward with small circles at your wrists. Make one low jump with both feet for each turn, just high enough for the rope to pass underneath. Land softly on the balls of both feet and keep an even rhythm.",
    "oedb-177": "Sit evenly on the saddle and rest your hands lightly on the handlebars with your elbows slightly bent. Keep a small bend in each knee when its pedal reaches the bottom. Keep your feet supported on the pedals and your hips steady as your legs press and return in a smooth rhythm.",
    "fitnesslog-kneeling-band-lat-pulldown": "Kneel tall facing a secure overhead anchor. Hold one handle in each hand with your palms facing each other. Begin with light tension. Pull both elbows toward your sides while keeping your ribs above your hips. Pause with the handles in front of your upper chest, then let your arms rise slowly as the band shortens.",
    "fitnesslog-low-platform-step-up": "Face a stable low step and plant your entire lead foot on top. Push through that foot to rise. Keep your hips level and let your lead knee travel in the same direction as your toes. Pause with a soft knee and your other foot hovering. Lower that foot to the floor first, then step off with the lead foot. Switch legs after the set.",
    "fitnesslog-forward-step-down-heel-tap": "The right foot stays on the step in this demo. Keep that whole foot planted. Bend your right knee slowly as your left heel reaches forward and down. Let the heel touch lightly, then rise using the leg on the step. Keep your pelvis level and your supporting knee in line with its toes. Repeat on the other side.",
    "fitnesslog-bent-knee-glute-bridge-march": "Lie on your back with your knees bent and both feet flat. Press through both feet to lift your hips into a bridge. Keep your pelvis level as you lift one bent knee toward your chest. Put that foot fully back down before lifting the other knee. Once both feet are planted again, lower your hips slowly.",
    "oedb-1740": "Lie on your back with your right knee bent and your right foot flat. Extend your left leg and keep it just off the floor. Rest your arms at your sides. Press through your right foot to lift your hips, keeping your pelvis level and your shoulders supported. Pause, then lower under control. Switch sides after the set.",
    "low-band-row": "Use a light band on a secure waist-height anchor. Face the anchor and keep your elbows close. Pull until your upper arms line up with your torso, then ease the band back slowly.",
    "single-arm-band-row": "Face a secure waist-height anchor and keep your chest and hips square. Pull one elbow close to your ribs. Stop when your upper arm lines up with your torso. Return slowly and switch sides.",
    "knee-warmup-slide": "Rest on your back. Slide your right heel toward your hips through an easy range. Keep your heel supported as you slide it away again. Let the knee bend and straighten gently.",
    "quad-set": "Place a small rolled towel under your right knee. Gently tighten the front of your thigh and press the back of your knee into the towel. Hold for five seconds, then release.",
    "shoulder-blade-set": "Keep your arms resting and your neck relaxed. Gently draw your shoulder blades back without shrugging. Hold lightly for five seconds. Let your shoulders relax before the next hold.",
    "shoulder-internal-rotation-hold": "Keep your right elbow by your ribs, bent at a right angle. Set your left hand against your right palm. Gently try to turn your right forearm toward your belly. Match the pressure with your left hand so your right forearm stays still. Ease off without shrugging or twisting.",
    "oedb-73": "Set the rack safeties or use a spotter. Keep both feet planted and your head, upper back, and hips supported. Wrap your thumbs around the bar and keep your wrists in line with your forearms. Lower the bar toward the middle of your chest. Pause at a depth you can control, then press up and slightly back over your shoulders. Keep the bar level.",
    "oedb-75": "Lie on a flat bench with both feet planted. Keep your head, upper back and hips supported. Lower both dumbbells beside your chest with your wrists in line with your forearms. Press up smoothly and keep the dumbbells separate.",
    "oedb-1083": "Lie face down with your legs long and look towards the mat. Lift both arms and your upper chest slightly. Reach diagonally into a Y with your thumbs pointing up. Keep your arms lifted as you bend your elbows towards your ribs to make a W. Reach straight out from your shoulders into a T with your thumbs up. Return to the diagonal reach as you lower with control.",
    "oedb-1215": "Lie face down with your legs long and both arms overhead. Look toward the floor as you lift your hands and upper chest a little. Keep your hips and lower legs on the mat. Sweep both straight arms wide until your hands are near your hips. Pause, then trace the same arc back overhead without letting your hands touch down.",
    "oedb-1366": "Start with your right foot forward and flat, and your left heel lifted. Hold one dumbbell beside each thigh with your palms facing in. Bend both knees to lower your hips, keeping your right knee in line with its toes. Pause with your left knee just above the floor, then press through the whole front foot to rise. Keep both feet in place. Switch which foot is forward to train the other side.",
    "oedb-1907": "Set one foot forward and flat and raise your back heel. Bend both knees to lower your hips, keeping the lead knee in line with its toes. Press through the front foot to stand. Keep both feet in place as you lower and rise. Stand tall before stepping to switch the lead foot.",
    "oedb-988": "Rest the top of your rear foot on a sturdy support and plant your whole front foot. Bend your front hip and knee to lower, letting your knee follow your toes. Keep both feet in place as you stand through your front foot. Step the rear foot down before switching sides.",
    "oedb-1732": "Face a secure anchor at face height and reach both hands toward it. Stand tall and keep light tension on the band. Bend your elbows outward and draw your hands apart beside your face. Pause with your shoulder blades drawn together, then let both hands travel forward slowly.",
    "openbody-band-pull-apart": "Stand upright and hold the band in front of your upper chest with both palms down. Pull both hands apart at the same height with your elbows long and your shoulders away from your ears. Keep your feet, hips, and ribs steady. Pause with the band near your chest, then bring your hands back in slowly.",
    "openbody-row-dumbbell-bent-over-e48eb744f6": "Hold a dumbbell in each hand with your palms facing one another. Keep both feet planted, soften your knees, and send your hips back. Let the weights hang beneath your shoulders with your neck following your back. Keep that hinge steady as you draw both elbows back alongside your ribs. Pause with the weights close to your sides, then lower slowly until your arms are long again.",
    "oedb-454": "Plant both palms and the balls of your feet, then lift your hips into an inverted V. Bend your elbows diagonally back as your head moves forward and down, just in front of your hands. Keep your chin gently tucked and your elbows over your wrists near the bottom. Pause with your head just above the floor, then press through both palms to return to the pike.",
    "oedb-1084": "Lie back with your knees bent and both feet planted. Start with one dumbbell above each side of your chest. Lower slowly with elbows angled out from your ribs. Let the backs of your upper arms touch the floor lightly with each wrist over its elbow. Pause and press both weights up together while keeping your hips and feet still.",
    "oedb-129": "Set the seat so the handles line up with the middle of your chest. Sit with your back against the pad and both feet flat. Wrap your thumbs around the grips and keep your wrists in line with your forearms. Press both handles forward together until your arms are nearly straight. Keep your back and feet steady as you guide the handles back.",
    "oedb-371": "Sit with your hips and back supported. Grasp the handles and set both feet flat on the platform. Keep your knees pointing in the same direction as your toes. Press the platform away evenly through both feet and stop just before your knees straighten fully. Guide the platform back at an even pace and keep your hips against the seat.",
    "oedb-2495": "Sit back in the seat and line up your knees with the machine's pivot. Place the roller just above the backs of your ankles and lower the thigh pad until it rests against your thighs. Hold the handles, bend both knees to draw the roller down and back, and pause briefly. Let the roller rise slowly while keeping your hips and back supported.",
    "oedb-369": "Sit back in the seat and line up your knees with the machine's pivot. Place the roller low across the fronts of your shins and hold the handles. Lift both lower legs slowly and stop just before your knees straighten fully. Lower the roller with control while your thighs and back stay against the pads.",
    "oedb-1194": "Set the cable at chest height and stand with your left side toward the machine for the side shown. Plant both feet, soften your knees, and hold the handle in both hands near your chest. Press straight ahead and pause. Keep your ribs and hips facing forward as you guide the handle back. Turn around to repeat with the cable on your other side.",
    "oedb-1143": "Place both feet flat on the platform and set your ankles against the pads. Adjust the bench so it supports your upper thighs and leaves your hips free to bend. Fold your arms across your chest. Lower slowly from your hips with your head following the line of your back. Rise until your torso and legs form a straight line, then pause.",
    "openbody-lat-pulldown-cable-e54b244975": "Adjust the pads so they hold your thighs down and plant both feet. Wrap your thumbs around the bar with your palms facing away and your hands slightly wider than your shoulders. Keep your torso steady as you draw both elbows down and bring the bar toward your upper chest. Pause briefly, then guide the bar back overhead until your arms are long again.",
    "oedb-348": "Stand tall with a dumbbell at each side. Keep your feet planted and your elbows softly bent. Raise both arms out and slightly forward until the weights are just below shoulder height. Keep your ribs steady and your wrists in line with your forearms. Pause briefly, then lower both weights under control.",
    "oedb-294": "Rest your upper back across the edge of a stable flat bench. Set the padded bar across your hip crease and steady it with both hands. Plant both feet so your shins are nearly vertical at the top. Press through your feet to lift your hips until your shoulders, hips, and knees line up. Pause, then lower your hips slowly while keeping your upper back supported.",
    "oedb-1388": "Shift onto your right foot and keep a small bend in your right knee. Send your hips back and tip your torso forward as your left leg reaches behind you. Keep your back long and your pelvis square to the floor as you hinge. Pause at a depth you can control. Press through your right foot to stand tall, set your left foot down, and repeat on the other side.",
    "oedb-1652": "Stand with both feet planted and a dumbbell in each hand in front of your thighs. Soften your knees. Send your hips back as the weights travel close to your thighs and shins. Keep your arms long, with your head following the line of your back. Stop at a depth you can control, then bring your hips forward to stand tall.",
    "oedb-1700": "Stand with both feet planted and your knees slightly bent. Send your hips back and keep the bar close to your legs. Let your arms hang straight. Move your hips forward to stand tall and bring the bar back to the start.",
    "oedb-184": "Stand with feet hip-width apart and the bar on the floor over the middle of your feet. Bend your hips and knees and grip the bar overhand with both hands just outside your shins. Brace, keep your arms long, and push through the floor to stand tall with the bar close. Send your hips back to lower it, then bend your knees once the bar has passed them. Set it back on the floor with control.",
    "oedb-960": "Set the kettlebell on the floor a short distance in front of you. Send your hips back, soften your knees, and grip it with both hands. Hike it back between your thighs. Drive through your hips to stand tall and let the bell float to chest height with your arms long. As it swings back, hinge at your hips. After the last swing, guide the bell to the floor in front of you.",
    "oedb-687": "Start with the bar across the front of your shoulders and your hands just outside shoulder width. Plant your feet and keep your hips and knees still. Move your chin back slightly as you press the bar straight up. Once it clears your forehead, bring your head under the bar and finish with your arms straight. Move your chin back again and lower the bar to your shoulders with control.",
    "oedb-2502": "For the right side shown, set your left foot forward and place your left hand on a sturdy bench. Hinge at your hips and let the dumbbell hang from your right hand. Pull your right elbow toward your hip while keeping your chest and hips facing the floor. Pause, then lower slowly to a long arm. Switch your hand and stance to repeat on the other side.",
    "oedb-1117": "Sit tall with both feet braced and your knees slightly bent. Pull the narrow handle toward your lower ribs with your elbows close. Pause, then straighten your arms slowly without rocking your trunk.",
    "openbody-squat-barbell-high-bar-45849dfcd0": "Start standing with the bar already resting across your upper traps at the base of your neck. Hold it steady with both hands and plant your heels and the balls of your feet. Bend your hips and knees together, letting your knees follow your toes. Lower until your thighs are close to parallel with the floor if you can keep control. Pause briefly, then press through both feet to stand tall.",
    "oedb-1312": "Stand with your feet about shoulder width apart and your toes slightly out. Keep your heels and the balls of your feet planted. Bend your hips and knees together and let your knees follow your toes. Lower to a depth you can control, then press through both feet to stand.",
    "oedb-475": "Grip the bar with your palms facing away and your thumbs wrapped around it. Place your hands just wider than your shoulders. Keep your legs quiet as you draw your shoulders and elbows down. Let your chin clear the bar with your neck neutral, then lower smoothly to the start.",
    "openbody-pull-up-band-assisted-3e8addc4e3": "Grip the bar with your palms facing away and keep one foot seated in the loop. Draw your elbows down until your chin clears the bar. Lower smoothly to a long hang as the band stretches again.",
    "oedb-194": "Grip two stable parallel bars and support yourself with straight arms. Keep your feet off the floor and still. Let your chest lean slightly forward as you bend your elbows back. Lower as far as you can control, with your shoulders approaching elbow height. Press through both hands to return to straight-arm support.",
    "oedb-152": "Grip the bar with your palms toward you and wrap your thumbs around it. Brace your middle and keep your legs quiet. Pull your elbows down in front of your ribs until your chin is just above the bar. Pause with your neck relaxed, then lower slowly until your arms extend overhead again.",
    "oedb-1435": "Take a closed overhand grip just wider than your shoulders. Keep your legs quiet and your arms long. Draw both shoulder blades down and slightly together so your body rises a little. Pause with your elbows straight and your neck long. Lower slowly until you settle into the same steady hang.",
    "oedb-1198": "Take a closed overhand grip just wider than your shoulders on a fixed low bar. Plant both heels and keep a straight line from your head through your hips to your ankles. Draw both elbows back to bring your chest close to the bar. Lower your chest and hips together until your arms are long again.",
    "workoutdb-resistance-band-standing-an-fe6fc7dc0d": "Stand sideways to a secure chest-height anchor with both feet planted. Hold the band with both hands and reach straight forward at chest height. Keep your arms long and breathe while your hips and shoulders stay facing forward. Bring your hands back toward your chest with control. Face the other way to train the other side.",
    "openbody-mountain-climber": "Plant your palms flat under your shoulders in a straight high plank. Draw your right knee toward your ribs and let that foot hover. Send the right leg back as you bring the left knee in. Keep your palms planted and your hips steady as you switch quickly. Finish with both legs extended in the same straight plank.",
    "oedb-2507": "Put your forearms on the mat with your elbows under your shoulders. Tuck your toes and lift your knees. Keep your hips in line with your shoulders and ankles, with your head following the line of your spine. Breathe steadily as you hold, then lower your knees under control.",
    "openyoga-plank": "Place your palms on the mat with your wrists under your shoulders. Tuck your toes, lift your knees, and keep your head, hips, and heels in one line. Breathe during the hold, then lower both knees gently.",
    "fitnesslog-forearm-side-plank": "For the left side shown, lie on your left side and stack your feet. Place your left elbow directly under your shoulder, with the forearm on the floor. Lift your hips until your body makes a straight line. Keep your shoulders and hips stacked and breathe as you hold. Lower smoothly.",
    "fitnesslog-alternating-forward-lunge": "Stand tall, step forward with your right foot, and plant it flat. Bend both knees to lower under control. Let the front knee follow your toes and keep the rear heel lifted. Push through the front foot to return to your starting spot. Repeat by stepping forward with your left foot.",
    "oedb-986": "Stand with your feet wider than your shoulders and your toes pointing forward or slightly out. Keep both heels and the balls of your feet planted. Sit your hips back and bend your left knee in the direction of your toes while your right leg stays nearly straight. Push through your left foot to stand tall at center in the same wide stance. Repeat to the right with both feet in the same spots.",
    "oedb-1102": "Stand upright and step back onto the ball of one foot. Keep your front heel planted as both knees bend. Let your front knee travel in the same direction as your toes, with your rear knee lowering under control. Press through the front foot to stand. Bring the feet together and repeat on the other side.",
    "oedb-718": "Set your feet in front of you and lean against the wall. Keep your weight across both feet. Bend your knees and slide your back down to a height you can control. Hold there and keep breathing, with your knees pointing in the same direction as your feet. Press through the floor to slide back to standing.",
    "oedb-203": "Hold one dumbbell upright by its top end with both hands. Bring it close to your chest. With both feet flat, bend your hips and knees together and let your knees follow your toes. Lower only as far as you can keep your balance. Push through both feet to stand tall with the dumbbell still close.",
    "oedb-92": "Stand tall with a dumbbell in each hand and your palms facing forward. Keep your upper arms beside your ribs. Bend both elbows to lift the weights without swinging your shoulders. Keep your wrists straight through the lift and return. Lower both weights with control.",
    "oedb-1572": "Start on your hands and knees with your palms under your shoulders and your knees under your hips. Reach your right arm forward and your left leg back. Keep both hips level and look toward the mat. Return your hand and knee to the mat, then reach with your left arm and right leg."
  });
  let stopActive = null;

  function transcript(clip) {
    return Object.prototype.hasOwnProperty.call(transcripts, clip) ? transcripts[clip] : "";
  }

  function create() {
    const speech = window.speechSynthesis;
    const Utterance = window.SpeechSynthesisUtterance;
    let clip = null;
    let current = null;
    let repeat = false;
    let disposed = false;
    const listeners = new Set();

    function localVoice() {
      if (!speech || !Utterance) return null;
      const voices = speech.getVoices().filter((voice) =>
        voice.localService === true && /^en(?:-|$)/i.test(voice.lang));
      const locale = window.navigator?.language?.toLowerCase();
      return voices.find((voice) => voice.lang.toLowerCase() === locale) ??
        voices.find((voice) => voice.default) ?? voices[0] ?? null;
    }

    function canSpeak(id) {
      return !disposed && Boolean(transcript(id) && localVoice());
    }

    function state() {
      return { clip, playing: current !== null, repeat };
    }

    function notify() {
      const currentState = state();
      for (const listener of listeners) listener(currentState);
    }

    function forget() {
      current = null;
      if (stopActive === stop) stopActive = null;
    }

    function cancel() {
      if (!current) return false;
      forget();
      speech.cancel();
      return true;
    }

    function stop() {
      if (cancel()) notify();
    }

    function speak(voice) {
      try {
        const next = new Utterance(transcript(clip));
        next.voice = voice;
        next.lang = voice.lang;
        next.rate = 0.9;
        next.onend = () => {
          if (current !== next) return;
          const local = repeat ? localVoice() : null;
          if (!local || !speak(local)) {
            forget();
            notify();
          }
        };
        next.onerror = () => {
          if (current === next) {
            forget();
            notify();
          }
        };
        current = next;
        stopActive = stop;
        speech.speak(next);
        return true;
      } catch {
        forget();
        return false;
      }
    }

    speech?.addEventListener?.("voiceschanged", notify);

    return {
      canSpeak,
      setClip(value) {
        const next = transcript(value) ? value : null;
        if (disposed || clip === next) return;
        cancel();
        clip = next;
        repeat = false;
        notify();
      },
      toggle() {
        if (!clip || disposed) return;
        if (current) {
          stop();
          return;
        }
        const voice = localVoice();
        if (!voice) return;
        stopActive?.();
        speak(voice);
        notify();
      },
      setRepeat(value) {
        const next = Boolean(value);
        if (disposed || repeat === next) return;
        repeat = next;
        notify();
      },
      stop,
      onChange(listener) {
        if (disposed) return () => {};
        listeners.add(listener);
        listener(state());
        return () => listeners.delete(listener);
      },
      dispose() {
        cancel();
        disposed = true;
        listeners.clear();
        speech?.removeEventListener?.("voiceschanged", notify);
      }
    };
  }

  window.FitnessNarration = { create, transcript };
})();
