(() => {
  const STORAGE_KEY = "poker_sfx_enabled";
  let enabled = window.localStorage.getItem(STORAGE_KEY) !== "0";
  let ctx = null;

  function ensureCtx() {
    if (!enabled) return null;
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return null;
    if (!ctx) ctx = new AudioCtx();
    if (ctx.state === "suspended") {
      ctx.resume().catch(() => {});
    }
    return ctx;
  }

  function playTone(freq, duration, type = "sine", gainVal = 0.12, delay = 0) {
    const c = ensureCtx();
    if (!c) return;
    const now = c.currentTime + delay;
    const osc = c.createOscillator();
    const gain = c.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, now);
    gain.gain.setValueAtTime(0.0001, now);
    gain.gain.exponentialRampToValueAtTime(gainVal, now + 0.012);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + duration);
    osc.connect(gain);
    gain.connect(c.destination);
    osc.start(now);
    osc.stop(now + duration + 0.02);
  }

  function playNoiseBurst(duration, freq = 1800, gainVal = 0.08, delay = 0) {
    const c = ensureCtx();
    if (!c) return;
    const sampleCount = Math.floor(c.sampleRate * duration);
    const buffer = c.createBuffer(1, sampleCount, c.sampleRate);
    const data = buffer.getChannelData(0);
    for (let i = 0; i < sampleCount; i += 1) {
      data[i] = (Math.random() * 2 - 1) * Math.exp(-i / (sampleCount * 0.35));
    }
    const src = c.createBufferSource();
    src.buffer = buffer;
    const filter = c.createBiquadFilter();
    filter.type = "bandpass";
    filter.frequency.value = freq;
    const gain = c.createGain();
    gain.gain.value = gainVal;
    src.connect(filter);
    filter.connect(gain);
    gain.connect(c.destination);
    src.start(c.currentTime + delay);
  }

  const SFX = {
    isEnabled() {
      return enabled;
    },
    toggle() {
      enabled = !enabled;
      try {
        window.localStorage.setItem(STORAGE_KEY, enabled ? "1" : "0");
      } catch (_) {}
      if (enabled) SFX.chip();
      return enabled;
    },
    deal() {
      playNoiseBurst(0.07, 2400, 0.09, 0);
      playTone(420, 0.05, "triangle", 0.04, 0.01);
    },
    flip() {
      playNoiseBurst(0.08, 3200, 0.1, 0);
      playTone(620, 0.06, "sine", 0.05, 0.015);
    },
    chip() {
      playTone(2350, 0.06, "sine", 0.09, 0);
      playTone(3120, 0.07, "triangle", 0.06, 0.025);
    },
    check() {
      // Double table knock
      playTone(155, 0.055, "sine", 0.14, 0);
      playTone(140, 0.06, "sine", 0.12, 0.11);
    },
    fold() {
      playNoiseBurst(0.11, 950, 0.07, 0);
      playTone(220, 0.09, "sine", 0.04, 0.02);
    },
    allIn() {
      playTone(196, 0.38, "sawtooth", 0.07, 0);
      playTone(293.66, 0.36, "triangle", 0.09, 0.05);
      playTone(392, 0.42, "sine", 0.11, 0.1);
      playTone(587.33, 0.48, "sine", 0.09, 0.15);
    },
    win() {
      const notes = [523.25, 659.25, 783.99, 1046.5];
      notes.forEach((n, idx) => {
        playTone(n, 0.32, "triangle", 0.11, idx * 0.085);
      });
      playTone(2400, 0.08, "sine", 0.07, 0.36);
      playTone(3000, 0.08, "sine", 0.06, 0.43);
    },
    turn() {
      playTone(660, 0.1, "sine", 0.07, 0);
      playTone(880, 0.12, "sine", 0.07, 0.09);
    },
    tick() {
      playTone(980, 0.04, "sine", 0.05, 0);
    },
    pop() {
      playTone(520, 0.07, "sine", 0.07, 0);
      playTone(760, 0.08, "sine", 0.06, 0.04);
    },
    propHit(prop) {
      if (prop === "bomb") {
        playNoiseBurst(0.28, 320, 0.18, 0);
        playTone(90, 0.25, "sawtooth", 0.12, 0);
      } else if (prop === "champagne" || prop === "crown") {
        playTone(880, 0.14, "triangle", 0.08, 0);
        playTone(1318, 0.2, "sine", 0.08, 0.08);
      } else {
        playNoiseBurst(0.1, 1400, 0.1, 0);
        playTone(320, 0.1, "sine", 0.08, 0.02);
      }
    },
  };

  // Lightweight Confetti Celebration
  function launchConfetti(intensity = 70) {
    const canvas = document.getElementById("confetti-canvas");
    if (!canvas) return;
    const c2d = canvas.getContext("2d");
    canvas.width = window.innerWidth;
    canvas.height = window.innerHeight;

    const colors = ["#f3ce74", "#fde047", "#34d399", "#60a5fa", "#f472b6", "#ffffff"];
    const particles = [];
    for (let i = 0; i < intensity; i += 1) {
      particles.push({
        x: canvas.width * (0.2 + Math.random() * 0.6),
        y: canvas.height * 0.42 + (Math.random() - 0.5) * 80,
        vx: (Math.random() - 0.5) * 14,
        vy: -Math.random() * 12 - 4,
        w: 6 + Math.random() * 6,
        h: 4 + Math.random() * 4,
        rot: Math.random() * Math.PI * 2,
        vrot: (Math.random() - 0.5) * 0.24,
        color: colors[i % colors.length],
        life: 1,
      });
    }

    let frameId = null;
    function step() {
      c2d.clearRect(0, 0, canvas.width, canvas.height);
      let alive = 0;
      for (const p of particles) {
        p.x += p.vx;
        p.y += p.vy;
        p.vy += 0.32;
        p.vx *= 0.99;
        p.rot += p.vrot;
        p.life -= 0.013;
        if (p.life > 0 && p.y < canvas.height + 30) {
          alive += 1;
          c2d.save();
          c2d.globalAlpha = Math.max(0, p.life);
          c2d.translate(p.x, p.y);
          c2d.rotate(p.rot);
          c2d.fillStyle = p.color;
          c2d.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
          c2d.restore();
        }
      }
      if (alive > 0) {
        frameId = requestAnimationFrame(step);
      } else {
        c2d.clearRect(0, 0, canvas.width, canvas.height);
        if (frameId) cancelAnimationFrame(frameId);
      }
    }
    requestAnimationFrame(step);
  }

  window.PokerSFX = SFX;
  window.launchConfetti = launchConfetti;
})();
