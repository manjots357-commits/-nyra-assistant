/* Speaking state for the hooded CYBER scene: red slit eyes glow/pulse and the
   fog video reacts to the live voice level (0..1) from /api/avatar/speech.
   Usage: CyberVoiceFX.level(v) from an existing speech stream, or
          CyberVoiceFX.stream(token) to open the stream itself. */
(function () {
  "use strict";
  const IMG_W = 1600, POS_Y = 0.3;                       // cyber-hood.webp is square, object-position 50% 30%
  const EYES = [[0.425, 0.369], [0.572, 0.366]];         // eye centres as fractions of the image
  const EYE_SIZE = 0.15;                                 // glow diameter as fraction of rendered image width

  const img = document.querySelector('img[src$="cyber-hood.webp"]');
  const video = document.querySelector('video[src$="cyber-fog.mp4"]');
  if (!img) return;
  const host = img.parentElement;
  const glows = EYES.map(() => {
    const d = document.createElement("div");
    d.setAttribute("aria-hidden", "true");
    d.style.cssText = "position:absolute;border-radius:50%;pointer-events:none;opacity:0;" +
      "mix-blend-mode:screen;will-change:opacity,transform;" +
      "background:radial-gradient(closest-side,rgba(255,70,50,.95),rgba(255,20,20,.45) 45%,rgba(255,0,0,0) 100%)";
    host.appendChild(d);
    return d;
  });

  function place() {
    const r = img.getBoundingClientRect(), p = host.getBoundingClientRect();
    if (!r.width || !r.height) return;
    const s = Math.max(r.width, r.height) / IMG_W;       // object-fit: cover on a square source
    const ox = (r.width - IMG_W * s) * 0.5, oy = (r.height - IMG_W * s) * POS_Y;
    const size = IMG_W * s * EYE_SIZE;
    glows.forEach((g, i) => {
      g.style.width = g.style.height = size + "px";
      g.style.left = (r.left - p.left + ox + EYES[i][0] * IMG_W * s - size / 2) + "px";
      g.style.top = (r.top - p.top + oy + EYES[i][1] * IMG_W * s - size / 2) + "px";
    });
  }
  window.addEventListener("resize", place);
  img.addEventListener("load", place);
  place();

  let target = 0, stamp = 0, smooth = 0;
  function frame(t) {
    const live = performance.now() - stamp < 400 ? target : 0;
    smooth += (live - smooth) * 0.25;
    const on = smooth > 0.02;
    const pulse = on ? 0.5 + 0.5 * Math.sin(t / 110) : 0;  // fast heartbeat while speaking
    const a = on ? Math.min(1, 0.35 + smooth * 0.55 + pulse * 0.15) : 0;
    glows.forEach(g => { g.style.opacity = a; g.style.transform = "scale(" + (1 + smooth * 0.35 + pulse * 0.08) + ")"; });
    if (video) {
      video.style.transform = "scale(" + (1 + smooth * 0.05) + ")";
      video.style.filter = on ? "brightness(" + (1 + smooth * 0.9) + ") saturate(" + (1 + smooth * 0.6) + ")" : "";
      video.playbackRate = 1 + smooth * 1.6;
    }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);

  async function stream(token) {
    while (true) {
      try {
        const res = await fetch("/api/avatar/speech", { headers: { Authorization: "Bearer " + token } });
        if (res.status === 401) return;
        if (!res.ok || !res.body) throw new Error("no stream");
        const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
        let buf = "";
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          const lines = (buf + value).split("\n"); buf = lines.pop();
          if (lines.length) api.level(Number(lines[lines.length - 1]) || 0);
        }
      } catch (_) {}
      api.level(0);
      await new Promise(r => setTimeout(r, 1500));
    }
  }

  const api = window.CyberVoiceFX = {
    level(v) { target = Math.max(0, Math.min(1, +v || 0)); stamp = performance.now(); },
    stream,
  };
})();
