"use strict";

(() => {
  const tones = {
    work: [660],
    rest: [440],
    complete: [523, 660],
  };

  function create() {
    const Audio = window.AudioContext ?? window.webkitAudioContext;
    let context;
    let playing;

    async function enable() {
      if (!Audio) return false;
      try {
        context ??= new Audio();
        if (context.state !== "running") await context.resume();
        return context.state === "running";
      } catch {
        return false;
      }
    }

    function stop() {
      if (!playing) return;
      const current = playing;
      playing = undefined;
      current.gain.disconnect();
      current.oscillator.stop();
    }

    function play(kind) {
      if (context?.state !== "running" || !Object.hasOwn(tones, kind)) return false;
      stop();
      let oscillator;
      let gain;
      try {
        oscillator = context.createOscillator();
        gain = context.createGain();
        const cue = { oscillator, gain };
        oscillator.type = "sine";
        oscillator.connect(gain);
        gain.connect(context.destination);
        const time = context.currentTime;
        const spacing = 0.19;
        tones[kind].forEach((frequency, index) => {
          const start = time + index * spacing;
          oscillator.frequency.setValueAtTime(frequency, start);
          gain.gain.setValueAtTime(0, start);
          gain.gain.linearRampToValueAtTime(0.07, start + 0.015);
          gain.gain.linearRampToValueAtTime(0, start + 0.13);
        });
        oscillator.onended = () => {
          oscillator.disconnect();
          if (playing === cue) {
            gain.disconnect();
            playing = undefined;
          }
        };
        oscillator.start(time);
        oscillator.stop(time + tones[kind].length * spacing);
        playing = cue;
        return true;
      } catch {
        oscillator?.disconnect();
        gain?.disconnect();
        return false;
      }
    }

    return { available: Boolean(Audio), enable, play, stop };
  }

  window.FitnessIntervalAudio = { create };
})();
