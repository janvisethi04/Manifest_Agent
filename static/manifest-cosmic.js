
    (() => {
      const affirmations = [
        "The Universe is always working in my favor.",
        "Dear Universe, show me how good it gets.",
        "What I seek is already seeking me in divine timing.",
        "I am a magnet for aligned opportunities and abundance.",
        "I step into the center of my own light and trust the unfolding."
      ];
      let idx = 0;
      const btn = document.getElementById("affirmationRibbon");
      const text = document.getElementById("affirmationText");
      if (btn && text) {
        btn.addEventListener("click", () => {
          idx = (idx + 1) % affirmations.length;
          text.textContent = affirmations[idx];
        });
      }
      const canvas = document.getElementById("cosmicGlitterCanvas");
      if (canvas && canvas.getContext) {
        const ctx = canvas.getContext("2d");
        if (!ctx) return;
        const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
        let raf = 0;
        let width = 0, height = 0, dpr = 1;
        const resize = () => {
          dpr = Math.min(window.devicePixelRatio || 1, 2);
          width = window.innerWidth;
          height = window.innerHeight;
          canvas.width = Math.floor(width * dpr);
          canvas.height = Math.floor(height * dpr);
          ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        };
        const motes = Array.from({ length: Math.min(450, Math.ceil(window.innerWidth * window.innerHeight / 2200)) }, (_, i) => ({
          x: Math.random(), y: Math.random(), r: 0.35 + Math.random() ** 3 * 1.35,
          vx: (Math.random() - 0.5) * 0.00018, vy: -(0.00012 + Math.random() * 0.00028),
          phase: Math.random() * Math.PI * 2, speed: 1.1 + Math.random() * 2.4, gold: i % 5 !== 0
        }));
        const stars = Array.from({ length: Math.min(44, Math.ceil(window.innerWidth * window.innerHeight / 22000)) }, (_, i) => ({
          x: Math.random(), y: Math.random(), size: 4 + Math.random() ** 2 * 12,
          vx: (Math.random() - 0.5) * 0.00009, vy: -(0.00006 + Math.random() * 0.00015),
          phase: Math.random() * Math.PI * 2, speed: 0.9 + Math.random() * 1.6, eightPoint: i % 3 === 0
        }));
        const rays = Array.from({ length: 240 }, (_, i) => ({
          angle: (i / 240) * Math.PI * 2 + (Math.random() - 0.5) * 0.03,
          inner: 0.21 + Math.random() * 0.015, outer: 0.32 + Math.random() * 0.15,
          phase: Math.random() * Math.PI * 2, width: 0.35 + Math.random() * 0.6
        }));
        const drawStar = (x, y, size, alpha, eightPoint) => {
          ctx.save(); ctx.translate(x, y); ctx.globalAlpha = alpha;
          const grad = ctx.createRadialGradient(0, 0, 0, 0, 0, size * 1.2);
          grad.addColorStop(0, "rgba(255, 245, 212, 0.95)");
          grad.addColorStop(0.35, "rgba(244, 195, 95, 0.27)");
          grad.addColorStop(1, "rgba(244, 213, 141, 0)");
          ctx.fillStyle = grad; ctx.beginPath(); ctx.arc(0, 0, size * 1.2, 0, Math.PI * 2); ctx.fill();
          ctx.fillStyle = "#fff4d2";
          const spikes = eightPoint ? 4 : 2;
          for (let s = 0; s < spikes; s++) {
            ctx.save(); ctx.rotate((s * Math.PI) / spikes);
            const len = s % 2 === 0 ? size : size * 0.62;
            ctx.beginPath(); ctx.moveTo(0, -len);
            ctx.quadraticCurveTo(0.8, -0.8, len * 0.18, 0); ctx.quadraticCurveTo(0.8, 0.8, 0, len);
            ctx.quadraticCurveTo(-0.8, 0.8, -len * 0.18, 0); ctx.quadraticCurveTo(-0.8, -0.8, 0, -len);
            ctx.fill(); ctx.restore();
          }
          ctx.restore();
        };
        const render = (now) => {
          const reduced = motion.matches;
          const t = reduced ? 0 : now * 0.001;
          ctx.clearRect(0, 0, width, height);
          for (let w = 0; w < 3; w++) {
            const cx = width * (0.28 + w * 0.22) + Math.sin(t * 0.22 + w * 2) * 48;
            const cy = height * (0.35 + (w % 2) * 0.28) + Math.cos(t * 0.18 + w) * 38;
            const radius = Math.min(width, height) * (0.34 + w * 0.06);
            const g = ctx.createRadialGradient(cx, cy, 0, cx, cy, radius);
            g.addColorStop(0, w === 1 ? "rgba(244, 213, 141, 0.13)" : "rgba(42, 168, 184, 0.14)");
            g.addColorStop(0.55, w === 1 ? "rgba(230, 169, 75, 0.05)" : "rgba(20, 108, 126, 0.06)");
            g.addColorStop(1, "transparent");
            ctx.fillStyle = g; ctx.beginPath(); ctx.arc(cx, cy, radius, 0, Math.PI * 2); ctx.fill();
          }
          const cx = width * 0.5, cy = height * 0.5, maxDim = Math.max(width, height);
          const rot = reduced ? 0 : t * 0.015;
          ctx.save();
          for (const ray of rays) {
            const a = ray.angle + rot, pulse = 0.95 + 0.05 * Math.sin(t * 0.9 + ray.phase);
            const r1 = maxDim * ray.inner, r2 = maxDim * ray.outer * pulse;
            const x1 = cx + Math.cos(a) * r1, y1 = cy + Math.sin(a) * r1;
            const x2 = cx + Math.cos(a) * r2, y2 = cy + Math.sin(a) * r2;
            const rg = ctx.createLinearGradient(x1, y1, x2, y2);
            rg.addColorStop(0, "rgba(244, 213, 141, 0)"); rg.addColorStop(0.35, "rgba(244, 213, 141, 0.24)");
            rg.addColorStop(1, "rgba(255, 240, 198, 0.55)");
            ctx.strokeStyle = rg; ctx.lineWidth = ray.width;
            ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
            ctx.fillStyle = "rgba(255, 243, 208, 0.75)";
            ctx.beginPath(); ctx.arc(x2, y2, ray.width * 1.15, 0, Math.PI * 2); ctx.fill();
          }
          ctx.restore();
          for (const m of motes) {
            if (!reduced) { m.x = (m.x + m.vx + 1) % 1; m.y = (m.y + m.vy + 1) % 1; }
            const alpha = 0.22 + 0.78 * (0.5 + 0.5 * Math.sin(t * m.speed + m.phase));
            ctx.fillStyle = m.gold ? `rgba(248, 221, 152, ${alpha.toFixed(2)})` : `rgba(138, 226, 230, ${(alpha * 0.8).toFixed(2)})`;
            ctx.beginPath(); ctx.arc(m.x * width, m.y * height, m.r, 0, Math.PI * 2); ctx.fill();
          }
          for (const star of stars) {
            if (!reduced) { star.x = (star.x + star.vx + 1) % 1; star.y = (star.y + star.vy + 1) % 1; }
            const alpha = 0.3 + 0.7 * (0.5 + 0.5 * Math.sin(t * star.speed + star.phase));
            drawStar(star.x * width, star.y * height, star.size, alpha, star.eightPoint);
          }
          if (!reduced) raf = requestAnimationFrame(render);
        };
        const refresh = () => {
          cancelAnimationFrame(raf);
          resize();
          raf = requestAnimationFrame(render);
        };
        window.addEventListener("resize", refresh);
        motion.addEventListener("change", refresh);
        refresh();
      }
    })();
  