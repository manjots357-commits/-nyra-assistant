/* CYBER particle point-cloud talking face (Three.js, free, no paid APIs).
 *
 * Classic script: defines window.CyberAvatar = { mount(canvas, opts), setState(state) }.
 *  - three.js r160 comes from /static/vendor/three/ when vendored, else jsDelivr
 *    (pinned three@0.160.0) through an injected import map.
 *  - The canvas is a full-viewport layer behind the HUD. ~15k glowing points start
 *    scattered in deep space and swirl, wave by wave, into a head-and-shoulders face
 *    framed inside opts.anchor (the stage element). Ambient star-dust drifts behind.
 *  - Face source: dense surface samples of /static/cyber_3d.glb (skin, hair, eyes,
 *    brows, lashes; clothing/teeth/tongue skipped). Each point also carries the
 *    model's own jawOpen / blink / smile / brow morph deltas, so lip-sync and blinks
 *    move the real anatomy. The solid mesh is never rendered.
 *    No GLB (or it fails) -> a depth-mapped cloud sampled from /static/cyber_avatar.png.
 *    No WebGL / three.js -> opts.onFail(); the page keeps its static <img>.
 *  - Lip-sync is driven by opts.getLevel(): the real TTS envelope streamed from
 *    /api/avatar/speech (audio plays server-side).
 */
(function () {
  "use strict";
  const THREE_VERSION = "0.160.0";
  const CDN_BASE = "https://cdn.jsdelivr.net/npm/three@" + THREE_VERSION + "/";
  const LOCAL_BASE = "/static/vendor/three/";
  const ASSETS_URL = "/api/avatar/3d-assets";
  const PNG_URL = "/static/cyber_avatar.png";
  // N_FACE points are sampled from the model; N_STRAND more form procedural flowing hair locks.
  const N_FACE = 15000, N_STRAND = 6000, N_STARS = 5200;

  // Particle kinds (shader branches on these).
  const SKIN = 0, LIPS = 1, EYE = 2, BROW = 3, HAIR = 4, BODY = 5;
  const hex = (h) => [((h >> 16) & 255) / 255, ((h >> 8) & 255) / 255, (h & 255) / 255];
  const CYAN = hex(0x38bdf8), VIOLET = hex(0xa855f7), GOLD = hex(0xfbbf24), WHITE = hex(0xf4f6ff);
  const PALETTE = [CYAN, CYAN, VIOLET, VIOLET, GOLD, WHITE];
  const mix3 = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
  const smooth = (a, b, x) => { const t = Math.max(0, Math.min(1, (x - a) / (b - a))); return t * t * (3 - 2 * t); };

  let state = "STANDBY";
  let started = false;
  let cloudInfo = null;   // what the cloud was built from (CyberAvatar.info, for debugging)
  let replayFn = null;    // set once the renderer runs (CyberAvatar.replay)
  let live = null;        // current animation uniforms (CyberAvatar.live, read-only, for debugging/tests)

  function injectImportMap(base) {
    const s = document.createElement("script");
    s.type = "importmap";
    s.textContent = JSON.stringify({ imports: { three: base + "build/three.module.js", "three/addons/": base + "examples/jsm/" } });
    document.head.appendChild(s);
  }

  async function assets() {
    try {
      const r = await fetch(ASSETS_URL, { cache: "no-store" });
      if (r.ok) return await r.json();
    } catch (e) { /* server too old: assume nothing local */ }
    return { model: false, model_url: "", three_local: false };
  }

  function webglOK() {
    try {
      const c = document.createElement("canvas");
      return !!(window.WebGLRenderingContext && (c.getContext("webgl2") || c.getContext("webgl")));
    } catch (e) { return false; }
  }

  /* ------------------------------------------------------------------ */
  async function mount(el, opts) {
    if (started || !el) return;
    started = true;
    opts = opts || {};
    const onFail = opts.onFail || (() => {});
    if (!webglOK()) { console.info("CYBER avatar: WebGL unavailable, keeping static portrait."); onFail(); return; }

    const info = await assets();
    injectImportMap(info.three_local ? LOCAL_BASE : CDN_BASE);
    let THREE, GLTFLoader = null;
    try {
      THREE = await import("three");
      if (info.model && info.model_url) ({ GLTFLoader } = await import("three/addons/loaders/GLTFLoader.js"));
    } catch (e) {
      console.warn("CYBER avatar: three.js could not load (offline and not vendored?) -- keeping static portrait.", e);
      onFail();
      return;
    }
    try {
      run(THREE, GLTFLoader, el, info, opts);
    } catch (e) {
      console.warn("CYBER avatar: renderer failed -- keeping static portrait.", e);
      onFail();
    }
  }

  /* ------------------------------------------------------------------ */
  function run(THREE, GLTFLoader, el, info, opts) {
    const getLevel = opts.getLevel || (() => 0);
    const onReady = opts.onReady || (() => {});
    const onFail = opts.onFail || (() => {});
    const onAssemble = opts.onAssemble || (() => {});
    const anchor = opts.anchor || null;
    const reduce = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
    const motion = reduce ? 0.35 : 1;

    const renderer = new THREE.WebGLRenderer({ canvas: el, alpha: true, antialias: false, powerPreference: "high-performance" });
    renderer.setPixelRatio(Math.min(1.5, window.devicePixelRatio || 1));
    renderer.setClearColor(0x000000, 0);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(28, 1, 0.01, 80);

    // Face frame (world units). Replaced once the cloud is sampled.
    let frame = { cx: 0, cy: 0, cz: 0, span: 0.45, width: 0.5, eyeY: 0.06 };

    /* ---------------- face points ---------------- */
    const F = N_FACE + N_STRAND;
    const geo = new THREE.BufferGeometry();
    const attr = (name, size) => { const a = new THREE.BufferAttribute(new Float32Array(F * size), size); geo.setAttribute(name, a); return a.array; };
    const A = {
      position: attr("position", 3), normal: attr("normal", 3), aStart: attr("aStart", 3),
      aJaw: attr("aJaw", 3), aBlink: attr("aBlink", 3), aSmile: attr("aSmile", 3), aBrow: attr("aBrow", 3),
      aColor: attr("aColor", 3), aColor0: attr("aColor0", 3), aInfo: attr("aInfo", 4), aMisc: attr("aMisc", 2),
      aHair: attr("aHair", 2),   // flowing hair locks: (sway weight 0 root -> 1 tip, phase); 0 = not a lock
    };
    // Initial scatter: dots spread along the outer edges of the screen (aStart is in screen-edge
    // units: x/y = ±1 at the viewport border, scaled by uEdge in the shader). They drift there while
    // the model loads, then swirl inward into the face.
    for (let i = 0; i < F; i++) {
      const th = Math.random() * Math.PI * 2, cx = Math.cos(th), sn = Math.sin(th);
      const m = Math.max(Math.abs(cx), Math.abs(sn)), r = 0.68 + Math.pow(Math.random(), 0.6) * 0.5;
      A.aStart.set([(cx / m) * r, (sn / m) * r, (Math.random() * 2 - 1) * 0.6], i * 3);
      A.normal[i * 3 + 2] = 1;
      const c = PALETTE[(Math.random() * PALETTE.length) | 0];
      A.aColor0.set(c, i * 3); A.aColor.set(c, i * 3);
      A.aInfo.set([0.0024, Math.random(), 99, SKIN], i * 4);
      A.aMisc.set([0, 0.7], i * 2);
    }
    const U = live = {
      uTime: { value: 0 }, uAsm: { value: -100 }, uScale: { value: 1000 },
      uJaw: { value: 0 }, uBlink: { value: 0 }, uSmile: { value: 0 }, uBrow: { value: 0 },
      uListen: { value: 0 }, uThink: { value: 0 }, uVoice: { value: 0 }, uGlow: { value: 0 },
      uHeadRot: { value: new THREE.Matrix3() }, uPivot: { value: new THREE.Vector3() },
      uCenter: { value: new THREE.Vector3() }, uMouth: { value: new THREE.Vector3() },
      uEyeY: { value: 0 }, uSc: { value: 1 }, uEdge: { value: new THREE.Vector2(1, 1) },
    };
    const faceMat = new THREE.ShaderMaterial({
      uniforms: U, transparent: true, depthWrite: false, depthTest: false, blending: THREE.AdditiveBlending,
      vertexShader: `
        attribute vec3 aStart; attribute vec3 aJaw; attribute vec3 aBlink; attribute vec3 aSmile; attribute vec3 aBrow;
        attribute vec3 aColor; attribute vec3 aColor0; attribute vec4 aInfo; attribute vec2 aMisc; attribute vec2 aHair;
        uniform float uTime, uAsm, uScale, uJaw, uBlink, uSmile, uBrow, uListen, uThink, uVoice, uGlow, uEyeY, uSc;
        uniform mat3 uHeadRot; uniform vec3 uPivot, uCenter, uMouth; uniform vec2 uEdge;
        varying vec3 vColor; varying float vAlpha;
        void main() {
          float kind = aInfo.w, ph = aInfo.y;
          float isEye = 1.0 - step(0.5, abs(kind - 2.0));
          float isHair = 1.0 - step(0.5, abs(kind - 4.0));
          float strand = step(0.005, aHair.x);                            // procedural flowing lock
          // Anatomy: the model's own morph deltas, weighted live.
          vec3 p = position + aJaw * uJaw + aSmile * uSmile + aBrow * uBrow + aBlink * uBlink;
          p.y = mix(p.y, uEyeY, isEye * uBlink * 0.8);                  // eyes compress on blink
          // Flowing locks: roots stay put, tips sway with breathing and swing livelier while speaking.
          float hph = aHair.y * 6.283;
          vec3 hsw = vec3(sin(uTime * 0.9 + hph) * 0.007 + sin(uTime * 2.3 + hph * 1.7) * 0.0015,
                          sin(uTime * 1.5 + hph * 0.3) * 0.0012,
                          cos(uTime * 0.7 + hph) * 0.004);
          hsw.x += sin(uTime * 11.0 + hph * 3.0) * 0.0025 * uVoice;
          p += hsw * uSc * pow(aHair.x, 1.3) * (1.0 + uVoice * 0.8) * strand;
          // Thinking: an orbital wave flows over hair + forehead.
          float upper = max(isHair, smoothstep(uEyeY + 0.02 * uSc, uEyeY + 0.07 * uSc, position.y));
          float ang = atan(position.x - uCenter.x, position.z - uCenter.z);
          float wave = sin(ang * 5.0 + position.y / uSc * 55.0 - uTime * 3.2);
          p += normal * wave * 0.0035 * uSc * uThink * upper;
          // Head pose about the neck (shoulders stay put).
          vec3 rel = p - uPivot;
          p = uPivot + mix(rel, uHeadRot * rel, aMisc.x);
          vec3 n = mix(normal, uHeadRot * normal, aMisc.x);
          // Startup assembly: swirl in from the screen edges, wave by wave.
          float e = clamp((uAsm - aInfo.z) / 1.1, 0.0, 1.0);
          e = e < 0.5 ? 4.0 * e * e * e : 1.0 - pow(-2.0 * e + 2.0, 3.0) * 0.5;
          float sw = (1.0 - e) * (1.3 + ph * 0.7) + uTime * 0.03;
          float cs = cos(sw), sn = sin(sw);
          vec2 sxy = aStart.xy * (1.0 + sin(uTime * 0.4 + ph * 6.283) * 0.02);
          vec3 s = vec3((cs * sxy.x - sn * sxy.y) * uEdge.x, (sn * sxy.x + cs * sxy.y) * uEdge.y, aStart.z * uEdge.y) + uCenter;
          vec3 pos = mix(s, p, e);
          pos += n * sin(uTime * 2.1 + ph * 6.283) * 0.0005 * uSc * e;     // shimmer
          vec4 mv = modelViewMatrix * vec4(pos, 1.0);
          gl_Position = projectionMatrix * mv;
          // Fade points on the far side so the face reads crisply (hair/brows softer).
          vec3 fn = isHair > 0.5 && strand < 0.5 ? normalize(pos - uCenter) : n;   // hair cards are two-sided: face them radially
          float facing = dot(normalize(normalMatrix * fn), normalize(-mv.xyz));
          float cull = kind > 2.5 && kind < 3.5 ? 1.0 : smoothstep(-0.12, 0.32, facing);
          cull = mix(cull, max(cull, 0.15), isHair * (1.0 - strand));
          cull = mix(cull, smoothstep(-0.55, 0.05, facing), strand);     // locks: visible at the silhouette, hidden behind the head
          cull = mix(1.0, cull, e);
          float tw = 0.8 + 0.2 * sin(uTime * (1.2 + ph * 2.2) + ph * 40.0);
          float d = distance(position, uCenter) / uSc;
          float ripple = exp(-pow((d - fract(uTime * 0.55) * 0.34) / 0.02, 2.0)) * uListen;
          float dm = distance(position, uMouth) / uSc;
          float pulse = uVoice * exp(-dm * 13.0) * (0.55 + 0.45 * sin(uTime * 14.0 - dm * 90.0));
          float glint = strand * pow(0.5 + 0.5 * sin(position.y / uSc * 70.0 + uTime * 2.4 + aHair.y * 12.0), 8.0);
          float bright = tw * (1.0 + uGlow * 0.25 + ripple * 1.5 + pulse * 1.7 + glint * (0.8 + uVoice)) * (1.0 - isEye * uBlink * 0.7);
          vec3 col = mix(aColor0 * 0.75, aColor, e) * bright;
          col += vec3(0.45, 0.22, 0.78) * uThink * upper * (0.5 + 0.5 * wave) * 0.35;
          vColor = col;
          vAlpha = aMisc.y * cull * mix(0.6, 1.0, e);
          float sz = aInfo.x * uScale / -mv.z * (1.0 + ripple * 0.6 + pulse * 0.5) * mix(1.5, 1.0, e);
          gl_PointSize = clamp(sz, 1.0, 22.0);
        }`,
      fragmentShader: `
        varying vec3 vColor; varying float vAlpha;
        void main() {
          float r = length(gl_PointCoord - 0.5) * 2.0;
          if (r > 1.0) discard;
          float a = (exp(-r * r * 5.0) + (1.0 - r) * 0.25) * vAlpha;
          gl_FragColor = vec4(vColor, a);
        }`,
    });
    const face = new THREE.Points(geo, faceMat);
    face.frustumCulled = false;
    const root = new THREE.Group(); root.add(face); scene.add(root);

    /* ---------------- ambient star-dust (full viewport, depth parallax) ----------------
       Placed in view space so it always covers the whole screen: position.xy are screen
       coordinates (±1 = viewport edge, with margin), position.z a depth phase. Stars drift
       slowly toward the viewer (spreading outward) and nearer ones shift more with the pointer. */
    const sGeo = new THREE.BufferGeometry();
    const sPos = new Float32Array(N_STARS * 3), sCol = new Float32Array(N_STARS * 3), sInf = new Float32Array(N_STARS * 2);
    for (let i = 0; i < N_STARS; i++) {
      sPos.set([(Math.random() * 2 - 1) * 1.3, (Math.random() * 2 - 1) * 1.3, Math.random()], i * 3);
      sCol.set(mix3(PALETTE[(Math.random() * PALETTE.length) | 0], WHITE, Math.random() * 0.4), i * 3);
      const big = Math.random() < 0.06;                                // a few soft bokeh motes
      sInf.set([big ? 4 + Math.random() * 5 : 0.7 + Math.pow(Math.random(), 3) * 2.6, Math.random() + (big ? 2 : 0)], i * 2);
    }
    sGeo.setAttribute("position", new THREE.BufferAttribute(sPos, 3));
    sGeo.setAttribute("aColor", new THREE.BufferAttribute(sCol, 3));
    sGeo.setAttribute("aInfo", new THREE.BufferAttribute(sInf, 2));
    const SU = { uTime: { value: 0 }, uPR: { value: 1 }, uGlow: { value: 0 }, uTanH: { value: 0.25 }, uAspect: { value: 1.6 }, uMouse: { value: new THREE.Vector2() } };
    const stars = new THREE.Points(sGeo, new THREE.ShaderMaterial({
      uniforms: SU, transparent: true, depthWrite: false, depthTest: false, blending: THREE.AdditiveBlending,
      vertexShader: `
        attribute vec3 aColor; attribute vec2 aInfo; uniform float uTime, uPR, uGlow, uTanH, uAspect; uniform vec2 uMouse;
        varying vec3 vColor; varying float vAlpha;
        void main() {
          float big = step(2.0, aInfo.y), ph = fract(aInfo.y);
          float q = fract(position.z - uTime * 0.008);                    // 1 = far, 0 = at the viewer
          float dist = mix(0.6, 9.0, q);
          vec2 sp = position.xy * mix(1.45, 1.0, q);                       // approach = spread outward
          sp += vec2(sin(uTime * 0.05 + ph * 6.283), sin(uTime * 0.04 + ph * 9.1)) * 0.012;
          sp -= uMouse * (0.035 / dist);                                   // depth parallax
          vec4 mv = vec4(sp.x * dist * uTanH * uAspect, sp.y * dist * uTanH, -dist, 1.0);
          gl_Position = projectionMatrix * mv;
          float tw = 0.55 + 0.45 * sin(uTime * (0.6 + ph * 1.7) + ph * 30.0);
          vColor = aColor;
          float near = 1.0 - q;
          vAlpha = tw * (0.5 + uGlow * 0.15 + near * 0.4) * smoothstep(1.0, 0.85, q) * smoothstep(0.0, 0.06, q) * mix(1.0, 0.16, big);
          gl_PointSize = clamp(aInfo.x * uPR * (0.75 + 2.2 / dist) * (0.85 + 0.3 * tw), 1.0, 40.0);
        }`,
      fragmentShader: `
        varying vec3 vColor; varying float vAlpha;
        void main() { float r = length(gl_PointCoord - 0.5) * 2.0; if (r > 1.0) discard;
          gl_FragColor = vec4(vColor, exp(-r * r * 4.0) * vAlpha); }`,
    }));
    stars.frustumCulled = false;
    scene.add(stars);

    /* ---------------- camera: fit the face frame into the anchor rect ---------------- */
    const mouse = { x: 0, y: 0, tx: 0, ty: 0 };
    window.addEventListener("pointermove", (e) => {
      mouse.tx = Math.max(-1, Math.min(1, (e.clientX / Math.max(1, innerWidth)) * 2 - 1));
      mouse.ty = Math.max(-1, Math.min(1, (e.clientY / Math.max(1, innerHeight)) * 2 - 1));
    }, { passive: true });
    let vw = 0, vh = 0;
    function layout() {
      const W = Math.max(1, el.clientWidth), H = Math.max(1, el.clientHeight);
      if (W !== vw || H !== vh) { vw = W; vh = H; renderer.setSize(W, H, false); }
      const a = anchor ? anchor.getBoundingClientRect() : { left: 0, top: 0, width: W, height: H };
      const tanH = Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2);
      const fitH = Math.max(60, a.height * 1.15);
      let k = fitH / frame.span;                                   // CSS px per world unit
      if (frame.width * k > a.width * 1.15) k = (a.width * 1.15) / frame.width;
      const D = H / (2 * k * tanH);
      camera.aspect = W / H;
      camera.position.set(frame.cx, frame.eyeY, frame.cz + D);     // eye level, looking straight ahead
      const ax = a.left + a.width / 2, ay = a.top + a.height * 0.5;
      const dx = ax - W / 2, dy = ay - (H / 2 + (frame.eyeY - frame.cy) * k);
      camera.setViewOffset(W, H, -dx, -dy, W, H);
      camera.updateProjectionMatrix();
      U.uScale.value = 1.3 * renderer.getPixelRatio() * H / (2 * tanH);
      U.uEdge.value.set((W / 2) / k, (H / 2) / k);                    // viewport half-extent at the face (world units)
      SU.uPR.value = renderer.getPixelRatio();
      SU.uTanH.value = tanH; SU.uAspect.value = W / H;
      SU.uMouse.value.set(mouse.x, -mouse.y);
    }

    /* ---------------- fill the cloud from sampled points ---------------- */
    function applyCloud(c) {
      frame = c.frame;
      const sc = c.sc;
      U.uSc.value = sc; U.uEyeY.value = frame.eyeY;
      U.uPivot.value.copy(c.pivot); U.uCenter.value.copy(c.center); U.uMouth.value.copy(c.mouth);
      const n = c.count;
      for (let i = 0; i < F; i++) {
        const j = i % n;
        for (const key of ["position", "normal", "aJaw", "aBlink", "aSmile", "aBrow", "aColor"]) {
          A[key][i * 3] = c[key][j * 3]; A[key][i * 3 + 1] = c[key][j * 3 + 1]; A[key][i * 3 + 2] = c[key][j * 3 + 2];
        }
        A.aMisc[i * 2] = c.head[j]; A.aMisc[i * 2 + 1] = i < n ? c.alpha[j] : 0;
        A.aHair[i * 2] = c.aHair ? c.aHair[j * 2] : 0; A.aHair[i * 2 + 1] = c.aHair ? c.aHair[j * 2 + 1] : 0;
        // Wave-by-wave assembly: the face core first, then outward, with a little jitter.
        const px = c.position[j * 3] - c.center.x, py = c.position[j * 3 + 1] - c.center.y, pz = c.position[j * 3 + 2] - c.center.z;
        const dn = Math.min(1, Math.sqrt(px * px + py * py + pz * pz) / (0.3 * sc));
        // Delays <= ~0.9 s + 1.1 s flight: the face is locked in by ~2.0 s.
        A.aInfo[i * 4] = c.size[j]; A.aInfo[i * 4 + 2] = 0.05 + dn * (reduce ? 0.3 : 0.6) + Math.random() * (reduce ? 0.1 : 0.25);
        A.aInfo[i * 4 + 3] = c.kind[j];
      }
      for (const a of Object.values(geo.attributes)) a.needsUpdate = true;
      asm0 = t;
      try { onAssemble(); } catch (e) { /* HUD hook must never break the renderer */ }
      const kinds = [0, 0, 0, 0, 0, 0];
      for (let i = 0; i < n; i++) kinds[c.kind[i]]++;
      cloudInfo = { source: c.source, count: n, kinds: { skin: kinds[0], lips: kinds[1], eyes: kinds[2], brows: kinds[3], hair: kinds[4], body: kinds[5] }, strands: c.strands || 0, occluded: c.occluded || 0, frame, parts: c.parts || null };
    }

    /* ---------------- GLB sampling ---------------- */
    function sampleGLB(gltf) {
      const model = gltf.scene;
      model.updateMatrixWorld(true);
      let head = null, neck = null; const eyes = [], meshes = [];
      model.traverse((o) => {
        if (o.isMesh) meshes.push(o);
        const nm = (o.name || "").toLowerCase();
        if (!head && /(^|[^a-z])head$|^head|:head$/.test(nm) && !/top|end|_end/.test(nm) && !o.isMesh) head = o;
        if (!neck && /neck/.test(nm) && !/end/.test(nm) && !o.isMesh) neck = o;
        if (o.isBone && /(left|right)eye$|eye_?(l|r)$/.test(nm)) eyes.push(o);
      });
      const box = new THREE.Box3().setFromObject(model);
      const H = box.max.y - box.min.y || 1;
      const sc = H > 1 ? H / 1.75 : H / 0.45;
      const hp = head ? head.getWorldPosition(new THREE.Vector3()) : new THREE.Vector3((box.min.x + box.max.x) / 2, box.max.y - 0.2 * sc, (box.min.z + box.max.z) / 2);
      const eyeY = eyes.length ? eyes.reduce((s, e) => s + e.getWorldPosition(new THREE.Vector3()).y, 0) / eyes.length : hp.y + 0.095 * sc;
      const pivot = neck ? neck.getWorldPosition(new THREE.Vector3()) : new THREE.Vector3(hp.x, hp.y - 0.06 * sc, hp.z);
      const bottom = hp.y - 0.27 * sc, chinY = eyeY - 0.125 * sc;

      const roleOf = (m) => {
        const s = ((m.name || "") + " " + ((m.material && m.material.name) || "")).toLowerCase();
        if (/teeth|tongue|shoe|pant|glass/.test(s)) return null;
        if (/suit|outfit|shirt|cloth|top/.test(s)) return { kind: BODY, share: 0.13, size: 0.0026 };   // shoulders (points only)
        if (/eyebrow|brow/.test(s)) return { kind: BROW, share: 0.065, size: 0.0017 };
        if (/eyelash|lash/.test(s)) return { kind: BROW, share: 0.04, size: 0.0015 };
        if (/hair|ponytail|bun|bob/.test(s)) return { kind: HAIR, share: 0.19, size: 0.0025 };
        if (/high-poly|eye/.test(s)) return { kind: EYE, share: 0.055, size: 0.0021 };
        if (/^human\b|body|head|skin/.test(s)) return { kind: SKIN, share: 0.66, size: 0.0023 };
        return null;
      };
      const parts = meshes.map((m) => ({ m, role: roleOf(m) })).filter((p) => p.role);
      if (!parts.some((p) => p.role.kind === SKIN)) throw new Error("no skin/head mesh to sample");
      const shareSum = parts.reduce((s, p) => s + p.role.share, 0);

      const out = { position: [], normal: [], aJaw: [], aBlink: [], aSmile: [], aBrow: [], aColor: [], head: [], alpha: [], size: [], kind: [], lip: [] };
      const v = new THREE.Vector3(), v2 = new THREE.Vector3();
      const L = new THREE.Vector3(-0.35, 0.5, 0.8).normalize();
      let skinRef = 0, skinRefN = 0;

      const partLog = [];
      for (const { m, role } of parts) {
        const g = m.geometry, P = g.attributes.position, nv = P.count;
        const skinned = m.isSkinnedMesh && g.attributes.skinIndex;
        const world = (i, x, y, z, o) => { o.set(x, y, z); if (skinned) m.applyBoneTransform(i, o); return o.applyMatrix4(m.matrixWorld); };
        const Wp = new Float32Array(nv * 3);
        for (let i = 0; i < nv; i++) { world(i, P.getX(i), P.getY(i), P.getZ(i), v); Wp[i * 3] = v.x; Wp[i * 3 + 1] = v.y; Wp[i * 3 + 2] = v.z; }
        // Morph deltas carried into world space (exactly: skin(p + d) - skin(p)).
        const dict = {};
        for (const [k, idx] of Object.entries(m.morphTargetDictionary || {})) dict[k.toLowerCase()] = idx;
        const MA = (g.morphAttributes && g.morphAttributes.position) || [];
        const rel = g.morphTargetsRelative;
        function delta(names) {
          const idx = names.map((n) => dict[n]).filter((x) => x !== undefined && MA[x]);
          if (!idx.length) return null;
          const D = new Float32Array(nv * 3);
          for (let i = 0; i < nv; i++) {
            let dx = 0, dy = 0, dz = 0;
            for (const k of idx) {
              const M = MA[k];
              dx += M.getX(i) - (rel ? 0 : P.getX(i)); dy += M.getY(i) - (rel ? 0 : P.getY(i)); dz += M.getZ(i) - (rel ? 0 : P.getZ(i));
            }
            if (Math.abs(dx) + Math.abs(dy) + Math.abs(dz) < 1e-7) continue;
            world(i, P.getX(i) + dx, P.getY(i) + dy, P.getZ(i) + dz, v);
            D[i * 3] = v.x - Wp[i * 3]; D[i * 3 + 1] = v.y - Wp[i * 3 + 1]; D[i * 3 + 2] = v.z - Wp[i * 3 + 2];
          }
          return D;
        }
        const dJaw = delta(["jawopen"]) || delta(["mouthopen"]) || delta(["viseme_aa"]);
        const dBlink = delta(["eyeblinkleft", "eyeblinkright"]) || delta(["eyesclosed"]) || delta(["blink"]);
        const dSmile = delta(["mouthsmileleft", "mouthsmileright"]) || delta(["mouthsmile"]);
        const dBrow = delta(["browinnerup"]);
        const dLip = role.kind === SKIN ? (delta(["mouthrollupper", "mouthrolllower"]) || delta(["mouthpucker"])) : null;
        let lipMax = 0;
        const lipMag = dLip ? new Float32Array(nv) : null;
        if (dLip) for (let i = 0; i < nv; i++) { lipMag[i] = Math.hypot(dLip[i * 3], dLip[i * 3 + 1], dLip[i * 3 + 2]); lipMax = Math.max(lipMax, lipMag[i]); }

        // Texture (colour detail + alpha mask for hair cards).
        let tex = null;
        const img = m.material && m.material.map && m.material.map.image;
        const UV = g.attributes.uv;
        if (img && UV && img.width) {
          try {
            const tw = Math.min(1024, img.width), th = Math.round(img.height * tw / img.width);
            const cv = document.createElement("canvas"); cv.width = tw; cv.height = th;
            const cx = cv.getContext("2d", { willReadFrequently: true }); cx.drawImage(img, 0, 0, tw, th);
            tex = { w: tw, h: th, d: cx.getImageData(0, 0, tw, th).data, flip: m.material.map.flipY };
          } catch (e) { tex = null; }
        }
        const texAt = (u, vv) => {
          u -= Math.floor(u); vv -= Math.floor(vv); if (tex.flip) vv = 1 - vv;
          const o = ((Math.min(tex.h - 1, (vv * tex.h) | 0) * tex.w) + Math.min(tex.w - 1, (u * tex.w) | 0)) * 4;
          return [tex.d[o] / 255, tex.d[o + 1] / 255, tex.d[o + 2] / 255, tex.d[o + 3] / 255];
        };

        // Area-weighted triangle table, restricted to head / neck / shoulders.
        const I = g.index ? g.index.array : null, nt = I ? I.length / 3 : nv / 3;
        const tris = [], cum = [];
        let total = 0;
        for (let f = 0; f < nt; f++) {
          const a = I ? I[f * 3] : f * 3, b = I ? I[f * 3 + 1] : f * 3 + 1, c = I ? I[f * 3 + 2] : f * 3 + 2;
          const cy = (Wp[a * 3 + 1] + Wp[b * 3 + 1] + Wp[c * 3 + 1]) / 3;
          const cxw = (Wp[a * 3] + Wp[b * 3] + Wp[c * 3]) / 3 - hp.x;
          const czw = (Wp[a * 3 + 2] + Wp[b * 3 + 2] + Wp[c * 3 + 2]) / 3 - hp.z;
          if (cy < bottom - 0.01 * sc || Math.abs(cxw) > 0.25 * sc) continue;
          v.set(Wp[b * 3] - Wp[a * 3], Wp[b * 3 + 1] - Wp[a * 3 + 1], Wp[b * 3 + 2] - Wp[a * 3 + 2]);
          v2.set(Wp[c * 3] - Wp[a * 3], Wp[c * 3 + 1] - Wp[a * 3 + 1], Wp[c * 3 + 2] - Wp[a * 3 + 2]);
          const area = v.cross(v2).length() / 2;
          if (!(area > 0)) continue;
          let w = 1;
          if (role.kind === SKIN) {
            w = cy > chinY - 0.01 * sc ? (czw > 0 ? 3.2 : 1.1) : 0.5;   // dense face, lighter shoulders
            // Crisper lips and eyelid contours (they carry lip-sync and blinks).
            if (lipMag && lipMax > 0) w *= 1 + 2.5 * smooth(0.5, 0.8, (lipMag[a] + lipMag[b] + lipMag[c]) / (3 * lipMax));
            const ey = Math.abs(cy - eyeY), ex = Math.abs(cxw);
            if (czw > 0 && ey < 0.022 * sc && ex > 0.008 * sc && ex < 0.06 * sc) w *= 1.6;
          }
          total += area * w; tris.push(a, b, c); cum.push(total);
        }
        if (!cum.length) { partLog.push({ mesh: m.name, kind: role.kind, tris: 0 }); continue; }
        const want = Math.round(N_FACE * role.share / shareSum);
        let got = 0, tries = 0, y0 = 1e9, y1 = -1e9;
        const N3 = new THREE.Vector3();
        while (got < want && tries < want * 6) {
          tries++;
          const r = Math.random() * total;
          let lo = 0, hi = cum.length - 1;
          while (lo < hi) { const mid = (lo + hi) >> 1; if (cum[mid] < r) lo = mid + 1; else hi = mid; }
          const a = tris[lo * 3], b = tris[lo * 3 + 1], c = tris[lo * 3 + 2];
          let r1 = Math.random(), r2 = Math.random();
          if (r1 + r2 > 1) { r1 = 1 - r1; r2 = 1 - r2; }
          const w0 = 1 - r1 - r2;
          const lerp = (arr, k) => arr ? arr[a * 3 + k] * w0 + arr[b * 3 + k] * r1 + arr[c * 3 + k] * r2 : 0;
          let col = null;
          if (tex) {
            const u = UV.getX(a) * w0 + UV.getX(b) * r1 + UV.getX(c) * r2, vv = UV.getY(a) * w0 + UV.getY(b) * r1 + UV.getY(c) * r2;
            col = texAt(u, vv);
            if (col[3] < 0.4) continue;                                    // transparent part of a hair card
          }
          const x = lerp(Wp, 0), y = lerp(Wp, 1), z = lerp(Wp, 2);
          v.set(Wp[b * 3] - Wp[a * 3], Wp[b * 3 + 1] - Wp[a * 3 + 1], Wp[b * 3 + 2] - Wp[a * 3 + 2]);
          v2.set(Wp[c * 3] - Wp[a * 3], Wp[c * 3 + 1] - Wp[a * 3 + 1], Wp[c * 3 + 2] - Wp[a * 3 + 2]);
          N3.crossVectors(v, v2).normalize();
          let kind = role.kind;
          const lipAmt = dLip && lipMax > 0 ? Math.hypot(lerp(dLip, 0), lerp(dLip, 1), lerp(dLip, 2)) / lipMax : 0;
          if (kind === SKIN && lipAmt > 0.45 && N3.z > -0.2) kind = LIPS;
          else if (kind === SKIN && y < chinY) kind = BODY;
          const lum = col ? 0.3 * col[0] + 0.59 * col[1] + 0.11 * col[2] : 0.6;
          if (kind === SKIN && col) { skinRef += lum; skinRefN++; }
          out.position.push(x, y, z); out.normal.push(N3.x, N3.y, N3.z);
          for (const [key, D] of [["aJaw", dJaw], ["aBlink", dBlink], ["aSmile", dSmile], ["aBrow", dBrow]]) out[key].push(lerp(D, 0), lerp(D, 1), lerp(D, 2));
          out.kind.push(kind); out.lip.push(lipAmt);
          out.head.push(smooth(pivot.y - 0.03 * sc, pivot.y + 0.035 * sc, y));
          out.size.push(role.size * (0.75 + Math.random() * 0.6) * (kind === BODY ? 1.15 : 1) * sc);
          const fade = smooth(bottom, bottom + 0.08 * sc, y) * (1 - smooth(0.16 * sc, 0.25 * sc, Math.abs(x - hp.x)));
          out.alpha.push(fade);
          out.aColor.push(lum, N3.dot(L), N3.z);                            // provisional; coloured below
          got++; y0 = Math.min(y0, y); y1 = Math.max(y1, y);
        }
        partLog.push({ mesh: m.name, kind: role.kind, tris: cum.length, want, got, textured: !!tex, y0: +y0.toFixed(3), y1: +y1.toFixed(3) });
      }
      if (out.kind.length < 500) throw new Error("too few surface samples");
      skinRef = skinRefN ? skinRef / skinRefN : 0.6;

      // Head shape (skull ellipsoid) from the skin samples: drives the scalp tint and the hair locks.
      let rx = 0, zF = -1e9, zB = 1e9, topY = -1e9;
      for (let i = 0; i < out.kind.length; i++) {
        if (out.kind[i] !== SKIN) continue;
        const x = out.position[i * 3] - hp.x, dy = out.position[i * 3 + 1] - eyeY, z = out.position[i * 3 + 2];
        if (dy > 0.035 * sc && dy < 0.06 * sc) { rx = Math.max(rx, Math.abs(x)); zF = Math.max(zF, z); zB = Math.min(zB, z); }
        if (Math.abs(x) < 0.03 * sc) topY = Math.max(topY, eyeY + dy);
      }
      if (!(rx > 0.04 * sc && rx < 0.14 * sc)) rx = 0.075 * sc;
      if (!(zF - zB > 0.1 * sc && zF - zB < 0.3 * sc)) { zF = hp.z + 0.1 * sc; zB = hp.z - 0.1 * sc; }
      if (!(topY - eyeY > 0.07 * sc && topY - eyeY < 0.2 * sc)) topY = eyeY + 0.12 * sc;
      const hs = { cx: hp.x, cy: eyeY + 0.02 * sc, cz: (zF + zB) / 2, rx, ry: topY - eyeY - 0.02 * sc, rz: (zF - zB) / 2 };

      // Clean-up: with no depth test, forward-facing surfaces hidden *inside* the face (mouth cavity,
      // eye sockets, nostrils, tear ducts) glow through as stray clumps. Drop points that sit well
      // behind the front surface in a front-view depth map.
      const cell = 0.0045 * sc, GX = 72, GY = 80, gx0 = hp.x - GX * cell / 2, gy0 = chinY - 0.03 * sc;
      const zTop = new Float32Array(GX * GY).fill(-1e9);
      const cellOf = (i) => {
        const ix = Math.floor((out.position[i * 3] - gx0) / cell), iy = Math.floor((out.position[i * 3 + 1] - gy0) / cell);
        return ix < 0 || iy < 0 || ix >= GX || iy >= GY ? -1 : iy * GX + ix;
      };
      const solid = (k) => k === SKIN || k === LIPS || k === EYE;
      for (let i = 0; i < out.kind.length; i++) {
        const ci = solid(out.kind[i]) ? cellOf(i) : -1;
        if (ci >= 0) zTop[ci] = Math.max(zTop[ci], out.position[i * 3 + 2]);
      }
      const nRaw = out.kind.length, keep = new Uint8Array(nRaw).fill(1);
      let occluded = 0;
      for (let i = 0; i < nRaw; i++) {
        if (!solid(out.kind[i]) || out.normal[i * 3 + 2] < 0.15) continue;
        const ci = cellOf(i);
        if (ci >= 0 && out.position[i * 3 + 2] < zTop[ci] - 0.013 * sc) { keep[i] = 0; occluded++; }
      }
      if (occluded && occluded < nRaw * 0.15) {          // a larger share means an unexpected model pose: keep all
        const per = { position: 3, normal: 3, aJaw: 3, aBlink: 3, aSmile: 3, aBrow: 3, aColor: 3, head: 1, alpha: 1, size: 1, kind: 1, lip: 1 };
        for (const [key, w] of Object.entries(per)) {
          const src = out[key], dst = [];
          for (let i = 0; i < nRaw; i++) if (keep[i]) for (let k = 0; k < w; k++) dst.push(src[i * w + k]);
          out[key] = dst;
        }
      } else occluded = 0;
      const nS = out.kind.length;

      // Region colours: cyan/white skin contours, violet edges + hair, gold lips + sparkles, bright eyes.
      let mx = 0, my = 0, mz = 0, mn = 0;
      for (let i = 0; i < nS; i++) {
        const lum = out.aColor[i * 3], lamb = Math.max(0, out.aColor[i * 3 + 1]), front = Math.max(0, out.aColor[i * 3 + 2]);
        const kind = out.kind[i], rnd = Math.random();
        let c, br, al = 0.85;
        if (kind === LIPS) {
          c = rnd < 0.2 ? mix3(GOLD, [1, 0.6, 0.75], 0.45) : mix3(GOLD, WHITE, 0.22); br = 0.95 + 0.25 * lamb;
          mx += out.position[i * 3]; my += out.position[i * 3 + 1]; mz += out.position[i * 3 + 2]; mn++;
        } else if (kind === EYE) {
          if (lum < 0.08) { c = VIOLET; br = 0.5; } else if (lum < 0.45) { c = mix3(CYAN, WHITE, 0.3); br = 1.35; } else { c = WHITE; br = 0.55; }
        } else if (kind === BROW) {
          c = rnd < 0.2 ? GOLD : mix3(VIOLET, WHITE, 0.18); br = 0.9; al = 0.75;
        } else if (kind === HAIR) {
          c = rnd < 0.1 ? GOLD : rnd < 0.15 ? WHITE : mix3(VIOLET, CYAN, smooth(0.45, 1, lamb) * 0.75); br = 0.85 + 0.4 * Math.abs(out.aColor[i * 3 + 1]); al = 0.95;
        } else if (kind === BODY) {
          const d = smooth(chinY, bottom, out.position[i * 3 + 1]);
          c = rnd < 0.05 ? GOLD : mix3(CYAN, VIOLET, d * 0.8 + (1 - front) * 0.3); br = 0.65 + 0.35 * lamb; al = 0.85;
        } else {
          c = mix3(CYAN, WHITE, 0.2 + 0.6 * smooth(0.4, 0.95, lamb));
          c = mix3(c, VIOLET, smooth(0.45, 0.95, 1 - front) * 0.7);
          if (rnd < 0.06) c = GOLD;
          const lf = Math.max(0.35, Math.min(1.25, lum / skinRef));
          br = (0.62 + 0.55 * lamb) * Math.pow(lf, 1.4);
          // Scalp above the hairline (lower toward the back) reads as a soft hair cap, not bare skin.
          const hz = (out.position[i * 3 + 2] - hs.cz) / hs.rz;
          if (out.position[i * 3 + 1] > eyeY + 0.085 * sc - 0.05 * sc * smooth(0.4, -0.3, hz)) {
            c = rnd < 0.05 ? GOLD : mix3(VIOLET, CYAN, 0.3 + 0.35 * Math.random()); br = 0.6 + 0.3 * lamb; al = 0.55;
          }
        }
        out.aColor[i * 3] = c[0] * br; out.aColor[i * 3 + 1] = c[1] * br; out.aColor[i * 3 + 2] = c[2] * br;
        out.alpha[i] *= al;
      }
      out.aHair = new Array(nS * 2).fill(0);
      const strands = addHairLocks(out, hs, sc, L);
      const count = out.kind.length;
      const mouth = mn ? new THREE.Vector3(mx / mn, my / mn, mz / mn) : new THREE.Vector3(hp.x, eyeY - 0.072 * sc, hp.z + 0.1 * sc);
      let top = eyeY + 0.15 * sc;
      if (box.max.y > top - 0.03 * sc && box.max.y - eyeY < 0.3 * sc) top = box.max.y + 0.03 * sc;
      const fb = hp.y - 0.19 * sc;
      const fr = { cx: hp.x, cy: (top + fb) / 2, cz: hp.z, span: top - fb, width: 0.5 * sc, eyeY };
      const res = { source: "glb", parts: partLog, count, strands, occluded, sc, frame: fr, pivot, mouth, center: new THREE.Vector3(hp.x, eyeY - 0.03 * sc, hp.z + 0.03 * sc) };
      for (const k of Object.keys(out)) res[k] = out[k];
      return res;
    }

    /* ---------------- procedural flowing hair locks ----------------
       Each lock leaves a centre part on the crown, arcs over the skull ellipsoid `hs` to the temple /
       behind the ear, then falls past the jaw toward the shoulders with a gentle S-curve and flare.
       Front locks frame the face; back locks give volume when the head turns. Appended to `out`. */
    function addHairLocks(out, hs, sc, L) {
      const locks = 150, per = Math.floor(N_STRAND / locks), tA = 0.26;   // tA: share of a lock on the scalp
      const onSkull = (side, th, ps, r) => {
        const sx = Math.sin(th) * Math.sin(ps), sy = Math.cos(th), sz = Math.sin(th) * Math.cos(ps);
        const nx = side * sx / hs.rx, ny = sy / hs.ry, nz = sz / hs.rz, nl = Math.hypot(nx, ny, nz) || 1;
        return [hs.cx + side * hs.rx * r * sx, hs.cy + hs.ry * r * sy, hs.cz + hs.rz * r * sz, nx / nl, ny / nl, nz / nl];
      };
      let made = 0;
      for (let k = 0; k < locks; k++) {
        const side = k % 2 ? 1 : -1, u = Math.min(1, ((k >> 1) + Math.random()) / (locks / 2)) * 0.85;   // front -> back
        const psi0 = (0.12 + u * 0.8) * Math.PI, psiE = (0.36 + u * 0.5) * Math.PI;   // azimuth from the front
        const th0 = 0.08 + Math.random() * 0.12, thE = 1.55 + Math.random() * 0.15;
        const len = (0.16 + Math.random() * 0.1 + (1 - u) * 0.02) * sc;              // fall below the temple
        const flare = (0.03 + Math.random() * 0.04) * sc, rE = 1.06 + Math.random() * 0.1, wav = Math.random() * 6.283, ph = Math.random();
        const hue = Math.random(), lockA = 0.6 + Math.random() * 0.3, thick = (0.004 + Math.random() * 0.004) * sc;
        const [ex, ey, ez] = onSkull(side, thE, psiE, rE);
        const enx = side * Math.sin(psiE), enz = Math.cos(psiE);
        for (let q = 0; q < per; q++) {
          const t = Math.random();
          let x, y, z, nx, ny, nz, fall = 0;
          if (t < tA) {
            const a = t / tA;
            [x, y, z, nx, ny, nz] = onSkull(side, th0 + (thE - th0) * a, psi0 + (psiE - psi0) * Math.min(1, a * 1.6), 1.05 + (rE - 1.05) * a);
          } else {
            fall = (t - tA) / (1 - tA);
            // Hug the cheek/jaw first (slight inward S), then flare out over the shoulders.
            x = ex + side * (-hs.rx * 0.06 * Math.sin(Math.PI * smooth(0, 0.5, fall)) + flare * Math.pow(smooth(0.2, 1, fall), 1.3) + 0.006 * sc * Math.sin(fall * 4.5 + wav));
            y = ey - len * fall;
            z = ez - 0.02 * sc * fall * u + 0.004 * sc * Math.sin(fall * 3.7 + wav);
            nx = enx; ny = 0; nz = enz;
          }
          // Soft lock thickness (a little looser toward the tips).
          const j = thick * (1 + fall * 0.8);
          x += (Math.random() - 0.5) * j * 2; y += (Math.random() - 0.5) * j; z += (Math.random() - 0.5) * j * 2;
          out.position.push(x, y, z); out.normal.push(nx, ny, nz);
          for (const key of ["aJaw", "aBlink", "aSmile", "aBrow"]) out[key].push(0, 0, 0);
          out.kind.push(HAIR); out.lip.push(0);
          out.head.push(1 - 0.3 * fall);                                    // tips trail the head a little
          out.size.push(0.0021 * sc * (0.7 + Math.random() * 0.6) * (1 - 0.3 * fall));
          out.alpha.push(lockA * (1 - smooth(0.75, 1, fall)));
          out.aHair.push(t < tA ? 0.01 : 0.02 + 0.98 * fall, ph);
          const rnd = Math.random(), lamb = Math.max(0, nx * L.x + ny * L.y + nz * L.z);
          const c = rnd < 0.06 ? GOLD : rnd < 0.1 ? mix3(WHITE, CYAN, 0.3) : mix3(VIOLET, CYAN, Math.min(1, 0.15 + 0.5 * hue + 0.3 * fall));
          const br = 0.7 + 0.35 * lamb;
          out.aColor.push(c[0] * br, c[1] * br, c[2] * br);
          made++;
        }
      }
      return made;
    }

    /* ---------------- PNG fallback: depth-mapped cloud from the portrait ---------------- */
    function samplePNG(img) {
      // Head-and-shoulders crop of the 896x1200 portrait (eyes ~y 283, mouth ~y 372).
      const sx = img.width / 896, sy = img.height / 1200;
      const crop = { x: 170 * sx, y: 70 * sy, w: 556 * sx, h: 570 * sy };
      const cw = 278, ch = 285;
      const cv = document.createElement("canvas"); cv.width = cw; cv.height = ch;
      const cx = cv.getContext("2d", { willReadFrequently: true });
      cx.drawImage(img, crop.x, crop.y, crop.w, crop.h, 0, 0, cw, ch);
      const d = cx.getImageData(0, 0, cw, ch).data;
      const toSrc = (px, py) => [170 + px * 556 / cw, 70 + py * 570 / ch];   // in 896x1200 space
      const s = 0.42 / 570;                                                   // world units per source px
      const cand = [], cum = []; let total = 0;
      for (let py = 0; py < ch; py++) for (let px = 0; px < cw; px++) {
        const o = (py * cw + px) * 4, lum = (0.3 * d[o] + 0.59 * d[o + 1] + 0.11 * d[o + 2]) / 255;
        if (lum < 0.16) continue;
        total += Math.pow(lum, 1.4); cand.push(px, py, o); cum.push(total);
      }
      if (cum.length < 200) throw new Error("portrait too dark to sample");
      const out = { position: [], normal: [], aJaw: [], aBlink: [], aSmile: [], aBrow: [], aColor: [], head: [], alpha: [], size: [], kind: [] };
      const ell = (X, Y, cx0, cy0, rx, ry) => ((X - cx0) / rx) ** 2 + ((Y - cy0) / ry) ** 2;
      for (let n = 0; n < N_FACE; n++) {
        const r = Math.random() * total;
        let lo = 0, hi = cum.length - 1;
        while (lo < hi) { const mid = (lo + hi) >> 1; if (cum[mid] < r) lo = mid + 1; else hi = mid; }
        const o = cand[lo * 3 + 2];
        const [X, Y] = toSrc(cand[lo * 3] + Math.random(), cand[lo * 3 + 1] + Math.random());
        const R = d[o] / 255, G = d[o + 1] / 255, B = d[o + 2] / 255, lum = 0.3 * R + 0.59 * G + 0.11 * B;
        const x = (X - 448) * s, y = (283 - Y) * s;
        const ef = ell(X, Y, 448, 300, 100, 128), eh = ell(X, Y, 445, 255, 140, 175);
        let z = lum * 0.012 + (Math.random() - 0.5) * 0.004;
        if (ef < 1) z += 0.07 * Math.sqrt(1 - ef); else if (eh < 1) z += 0.045 * Math.sqrt(1 - eh); else z += 0.015;
        let kind = Y > 420 ? BODY : (ef < 1 ? SKIN : HAIR);
        if (ell(X, Y, 402, 283, 22, 14) < 1 || ell(X, Y, 494, 283, 22, 14) < 1) kind = EYE;
        if (ell(X, Y, 448, 372, 40, 13) < 1) kind = LIPS;
        out.position.push(x, y, z);
        const nx = (X - 448) / 130, ny = (300 - Y) / 170, nz = Math.max(0.35, 1 - Math.hypot(nx, ny) * 0.6);
        const nl = Math.hypot(nx, ny, nz); out.normal.push(nx / nl, ny / nl, nz / nl);
        // Jaw: chin + lower lip drop and push slightly forward; upper lip stays.
        const jw = ef < 1.15 && Y > 368 ? smooth(366, 378, Y) * Math.max(0, 1 - Math.abs(X - 448) / 105) : 0;
        out.aJaw.push(0, -0.022 * jw, 0.004 * jw);
        const corner = Math.exp(-ell(X, Y, 448, 372, 46, 16) * 1.5) * (kind === LIPS ? 1 : 0.4);
        out.aSmile.push((X - 448) * s * 0.12 * corner, 0.004 * corner, 0);
        out.aBlink.push(0, 0, 0);
        out.aBrow.push(0, ell(X, Y, 448, 250, 90, 22) < 1 ? 0.004 : 0, 0);
        out.head.push(1 - smooth(410, 470, Y));
        out.kind.push(kind);
        out.size.push(0.0024 * (0.75 + Math.random() * 0.6));
        out.alpha.push(0.8 * (1 - smooth(560, 640, Y)));
        let c = B > R * 1.25 ? mix3(VIOLET, CYAN, Math.min(1, G / Math.max(0.01, B) * 1.2)) : WHITE;
        c = mix3(c, WHITE, smooth(0.6, 0.95, lum) * 0.7);
        if (kind === LIPS) c = mix3(GOLD, WHITE, 0.2); else if (Math.random() < 0.06) c = GOLD;
        const br = kind === EYE ? 1.3 : 0.45 + 0.75 * lum;
        out.aColor.push(c[0] * br, c[1] * br, c[2] * br);
      }
      const top = (283 - 70) * s, bottom = (283 - 640) * s;
      const res = {
        source: "png", count: N_FACE, sc: 0.42 / 0.5, pivot: new THREE.Vector3(0, (283 - 440) * s, 0),
        mouth: new THREE.Vector3(0, (283 - 372) * s, 0.07), center: new THREE.Vector3(0, (283 - 320) * s, 0.04),
        frame: { cx: 0, cy: (top + bottom) / 2, cz: 0, span: top - bottom, width: 556 * s, eyeY: 0 },
      };
      for (const k of Object.keys(out)) res[k] = out[k];
      return res;
    }

    function loadPNG() {
      const img = new Image();
      img.onload = () => {
        try { applyCloud(samplePNG(img)); }
        catch (e) { console.warn("CYBER avatar: portrait sampling failed", e); onFail(); }
      };
      img.onerror = () => { console.warn("CYBER avatar: " + PNG_URL + " unavailable"); onFail(); };
      img.src = PNG_URL;
    }

    if (GLTFLoader && info.model && info.model_url) {
      new GLTFLoader().load(info.model_url, (gltf) => {
        let cloud = null;
        try { cloud = sampleGLB(gltf); } catch (e) { console.warn("CYBER avatar: GLB sampling failed -- using the portrait cloud.", e); }
        // The solid mesh is never shown: free its GPU-side resources right away.
        gltf.scene.traverse((o) => {
          if (o.geometry) o.geometry.dispose();
          if (o.material) [].concat(o.material).forEach((m) => { if (m.map) m.map.dispose(); m.dispose(); });
        });
        if (cloud) applyCloud(cloud); else loadPNG();
      }, undefined, (err) => { console.warn("CYBER avatar: could not load " + info.model_url + " -- using the portrait cloud.", err); loadPNG(); });
    } else {
      loadPNG();
    }

    /* ---------------- per-frame animation ---------------- */
    const s = { mouth: 0, lean: 0, gaze: 0, blink: 0, glow: 0, nextBlink: 2 + Math.random() * 2, blinkT: -1 };
    const ease = (dt, k) => 1 - Math.exp(-dt * k);
    // Syllable rhythm on top of the loudness envelope: open vowels, near-closed consonants.
    const syl = { seg: 0, len: 0.12, open: 0.85, vowel: true, jaw: 0 };
    const E = new THREE.Euler(), M4 = new THREE.Matrix4();
    let asm0 = 1e9;                       // scatter swirls until a cloud is applied

    function step(dt, t) {
      const speaking = state === "SPEAKING";
      const lvl = Math.max(0, Math.min(1, Number(getLevel()) || 0));
      const wantMouth = speaking ? lvl : 0;
      s.mouth += (wantMouth - s.mouth) * ease(dt, wantMouth > s.mouth ? 28 : (speaking ? 18 : 40));
      if (!speaking && s.mouth < 0.01) s.mouth = 0;
      s.lean += ((state === "LISTENING" ? 1 : 0) - s.lean) * ease(dt, 4);
      s.gaze += ((state === "THINKING" ? 1 : 0) - s.gaze) * ease(dt, 3);
      s.glow += ((state === "LISTENING" ? 1 : speaking ? 0.6 : state === "CONVERSATION" ? 0.3 : 0.1) - s.glow) * ease(dt, 4);
      // Blink every 3-5 s (~150 ms).
      if (s.blinkT < 0 && t >= s.nextBlink) s.blinkT = 0;
      if (s.blinkT >= 0) {
        s.blinkT += dt;
        const p = s.blinkT / 0.15;
        s.blink = p < 0.5 ? p * 2 : Math.max(0, 2 - p * 2);
        if (p >= 1) { s.blinkT = -1; s.blink = 0; s.nextBlink = t + 3 + Math.random() * 2; }
      }
      const m = s.mouth;
      if (m > 0.02) {
        syl.seg += dt;
        if (syl.seg >= syl.len) {
          syl.seg = 0;
          syl.vowel = !syl.vowel || Math.random() < 0.4;
          syl.open = syl.vowel ? 0.65 + Math.random() * 0.35 : 0.12 + Math.random() * 0.2;
          syl.len = syl.vowel ? 0.09 + Math.random() * 0.08 : 0.06 + Math.random() * 0.05;
        }
      }
      syl.jaw += (m * syl.open - syl.jaw) * ease(dt, 22);
      mouse.x += (mouse.tx - mouse.x) * ease(dt, 2.5);
      mouse.y += (mouse.ty - mouse.y) * ease(dt, 2.5);

      U.uTime.value = t; SU.uTime.value = t;
      U.uAsm.value = t - asm0;
      U.uJaw.value = Math.min(0.62, syl.jaw * 0.8);
      U.uVoice.value = m;
      U.uSmile.value = 0.18 * (1 - s.gaze) * Math.max(0, 1 - m * 1.5) + m * 0.08;
      U.uBrow.value = s.gaze * 0.45 + m * 0.25 * Math.max(0, Math.sin(t * 2.3));
      U.uBlink.value = s.blink;
      U.uListen.value = s.lean; U.uThink.value = s.gaze; U.uGlow.value = s.glow; SU.uGlow.value = s.glow;

      // Head: idle sway, look up when thinking, attentive tilt when listening, talk micro-nods,
      // and a gentle turn toward the pointer.
      const sway = motion * (1 - s.gaze * 0.6);
      E.set(
        Math.sin(t * 0.43) * 0.025 * sway - s.gaze * 0.12 + s.lean * 0.05 + m * 0.035 * Math.sin(t * 9) + mouse.y * 0.06 * motion,
        Math.sin(t * 0.31) * 0.06 * sway + s.gaze * 0.12 + mouse.x * 0.16 * motion,
        Math.sin(t * 0.37) * 0.025 * sway + s.lean * 0.04,
      );
      U.uHeadRot.value.setFromMatrix4(M4.makeRotationFromEuler(E));
      // Whole bust: breathing + leaning closer while listening + slight parallax.
      const sc = U.uSc.value;
      root.position.set(0, Math.sin(t * 1.5) * 0.0025 * sc * motion, s.lean * 0.03 * sc);
      root.rotation.y = mouse.x * 0.05 * motion;
    }

    /* ---------------- render loop (paused while the tab is hidden) ---------------- */
    let last = performance.now(), t = 0, readySent = false;
    function loop(now) {
      requestAnimationFrame(loop);
      if (document.hidden) { last = now; return; }
      const dt = Math.min(0.05, (now - last) / 1000 || 0.016);
      last = now; t += dt;
      step(dt, t);
      layout();
      renderer.render(scene, camera);
      if (!readySent) { readySent = true; onReady(); }
    }
    requestAnimationFrame(loop);
    replayFn = () => { if (cloudInfo) { asm0 = t; return true; } return false; };
  }

  window.CyberAvatar = {
    mount,
    setState(next) { state = String(next || "STANDBY"); },
    /** Re-run the edge-to-face assembly. Returns false until a cloud has been built. */
    replay() { return replayFn ? replayFn() : false; },
    get state() { return state; },
    get info() { return cloudInfo; },
    get live() { return live ? { jaw: live.uJaw.value, blink: live.uBlink.value, voice: live.uVoice.value, listen: live.uListen.value, think: live.uThink.value, asm: live.uAsm.value } : null; },
  };
})();
