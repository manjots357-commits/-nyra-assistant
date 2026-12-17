"use strict";
/* ============================================================
   Backend bridge — same contract as cyber.html
   ============================================================ */
const POLL_MS = 700;
let TOKEN = localStorage.getItem("cyber_token") || "";
let timer = null;
let speechStream = null;
let lastReplyShown = "";
const $ = (id) => document.getElementById(id);

async function api(path, opts = {}) {
  opts.headers = Object.assign({}, opts.headers || {}, { Authorization: "Bearer " + TOKEN });
  const res = await fetch(path, opts);
  if (res.status === 401) {
    stopPolling();
    renderMedia(null);
    $("login").removeAttribute("hidden");
    $("loginErr").textContent = "Token rejected.";
    throw new Error("unauthorized");
  }
  if (!res.ok) {
    const payload = await res.json().catch(() => ({})) || {};
    throw new Error(typeof payload.detail === "string" ? payload.detail : payload.error || "CYBER request failed.");
  }
  return res.json();
}
function postJSON(path, body){
  return api(path, { method:"POST", headers:{ "Content-Type":"application/json" }, body: JSON.stringify(body||{}) });
}

/* ============================================================
   State model (mirrors app.voice.state.VoiceState)
   ============================================================ */
const AV = {
  state: "STANDBY",      // STANDBY | LISTENING | THINKING | SPEAKING | ERROR
  intensity: 0.0,        // smoothed drive 0..1 for glow/motion
  pulse: 0.0,            // transient pulse (speaking/listening rings)
  notUnderstood: false,
  verified: false,
  audioLevel: 0,
  theme: "cyan",
  reactor: "sphere",
  speed: "normal",
};

function setState(s){
  if (!s) return;
  if (s === "IDLE") s = "STANDBY";
  if (AV.state !== s){
    const prev = AV.state;
    AV.state = s;
    // New wake-up / new listen: clear the old subtitle. lastReplyShown is kept,
    // so polling does not put the same old reply back.
    if ((prev === "STANDBY" && s !== "STANDBY") || s === "LISTENING") {
      const el = document.getElementById("subtitle");
      if (el) el.textContent = "";
    }
    if (s === "LISTENING" || s === "SPEAKING") AV.pulse = 1.0;
  }
  document.body.dataset.state = s;
  const map = {
    STANDBY:     {label:"STANDBY", sub:"", col:"#b5dced"},
    CONVERSATION:{label:"AWAKE", sub:"Ready for your next command", col:"#79e5fb"},
    LISTENING:   {label:"LISTENING", sub:"Microphone active", col:"#92efff"},
    THINKING:    {label:"THINKING", sub:"Processing your request", col:"#b6d5ff"},
    SPEAKING:    {label:"SPEAKING", sub:"CYBER is replying", col:"#ffca7d"},
    ERROR:       {label:"ERROR", sub:"Kuch galat ho gaya", col:"#ff9295"},
  };
  const m = map[s] || map.STANDBY;
  $("stLabel").textContent = m.label;
  $("stLabel").style.color = m.col;
  $("stLabel").style.textShadow = "0 0 18px " + m.col + "88";
  $("stSub").textContent = m.sub;
  const hints = {
    STANDBY: "Say “CYBER, wake up”",
    CONVERSATION: "Listening for your next command",
    LISTENING: "Go ahead, I’m listening.",
    THINKING: "Working on your request",
    SPEAKING: "Say “CYBER, stop” to interrupt",
    ERROR: "Open Diagnostics to check voice",
  };
  $("wakeHint").textContent = hints[s] || hints.STANDBY;
}

async function refresh(){
  const d = await api("/api/status");
  setState(d.ai_status);
  AV.notUnderstood = !!d.not_understood;
  AV.verified = !!d.speaker_verified;
  // wake-word pill
  const wakeOn = d.wake_word === "ON";
  $("wakePill").classList.toggle("on", wakeOn);
  $("wakePill").setAttribute("aria-pressed", wakeOn);
  if (d.ai_status === "STANDBY" && !wakeOn) $("wakeHint").textContent = "Wake word is off. Click Talk now.";
  applyHud(d.hud);
  renderChecks(d);
  renderMedia(d.hud_media);
  if (d.hud_tools) {
    $("imageShortcut").hidden = !d.hud_tools.image;
    $("phoneShortcut").hidden = !d.hud_tools.android;
  }
  // subtitle from latest CYBER turn
  const conv = d.conversation || {};
  const turns = conv.turns || conv.history || [];
  if (turns.length){
    const last = turns[turns.length - 1];
    const who = (last.role || last.speaker || "").toLowerCase();
    const txt = last.text || last.message || "";
    if (who.includes("cyber") || who.includes("assistant")){
      showReply(txt);
    }
  }
}

function renderChecks(status) {
  const labels = ["Wake word", "AI Provider", "TTS", "Voice Lock", "System resources"];
  const items = (status.checks || []).filter(item => labels.includes(item.label)).map(item =>
    item.label === "Voice Lock" && status.speaker_verified ? {...item, state: "Verified"} : item);
  if (status.wake?.last_error) {
    items.unshift({label: "Wake microphone", state: "Error", ok: false});
    $("voiceHint").textContent = status.wake.last_error;
  }
  if (status.config?.stt_provider) {
    items.push({label: "Command transcription", state: status.config.stt_provider, ok: true});
  }
  if (status.microphone) {
    items.push({label: "Windows microphone", state: status.microphone, ok: status.microphone === "ACTIVE"});
  }
  const key = JSON.stringify(items);
  const box = $("checks");
  if (box.dataset.status === key) return;
  box.dataset.status = key;
  box.replaceChildren(...items.map(item => {
    const row = document.createElement("div");
    row.className = "chk " + (item.ok ? "ok" : "bad");
    const label = document.createElement("span");
    label.textContent = item.label;
    const value = document.createElement("s");
    value.textContent = item.state || "";
    row.append(document.createElement("i"), label, value);
    return row;
  }));
}

let mediaId = null;
let mediaUrl = "";
async function renderMedia(item) {
  const nextId = item?.id || null;
  if (nextId === mediaId) return;
  mediaId = nextId;
  if (mediaUrl) URL.revokeObjectURL(mediaUrl);
  mediaUrl = "";
  $("mediaPreview").hidden = true;
  if ($("mediaDialog").open) $("mediaDialog").close();
  if (!nextId) return;
  try {
    const response = await fetch("/api/avatar/media/" + encodeURIComponent(nextId), {
      headers: {Authorization: "Bearer " + TOKEN},
    });
    if (!response.ok || !response.headers.get("content-type")?.startsWith("image/png")) throw new Error("Image preview unavailable.");
    const content = await response.blob();
    if (mediaId !== nextId) return;
    mediaUrl = URL.createObjectURL(content);
    $("orbitImage").src = mediaUrl;
    $("mediaTitle").textContent = item.title;
    $("mediaPreview").hidden = false;
  } catch (_) {
    if (mediaId === nextId) mediaId = null;
  }
}

let lastEffect = null;
let effectTimer;
function applyHud(hud) {
  if (!hud) return;
  AV.theme = hud.theme;
  AV.reactor = hud.reactor;
  AV.speed = hud.speed || "normal";
  document.body.dataset.theme = hud.theme;
  document.body.dataset.reactorSize = hud.size || "medium";
  document.body.dataset.reactorVisible = hud.reactor_visible !== false;
  document.body.dataset.previewOrbit = !!hud.orbit;
  $("themePicker").value = hud.theme;
  $("reactorPicker").value = hud.reactor;
  $("sizePicker").value = hud.size || "medium";
  $("speedPicker").value = AV.speed;
  $("reactorVisible").checked = hud.reactor_visible !== false;
  $("orbitPreview").checked = !!hud.orbit;
  $("voiceTools").hidden = !hud.diagnostics;
  $("navDiagnostics").setAttribute("aria-expanded", hud.diagnostics);
  if (hud.effect && lastEffect !== null && hud.effect_id !== lastEffect) {
    document.body.dataset.effect = hud.effect;
    clearTimeout(effectTimer);
    effectTimer = setTimeout(() => delete document.body.dataset.effect, 900);
  }
  lastEffect = hud.effect_id;
}

async function changeHud(preferences) {
  if (!connected()) return;
  try {
    applyHud(await postJSON("/api/avatar/preferences", preferences));
  } catch (error) {
    showStatus(error.message);
  }
}

function showStatus(message) {
  $("subtitle").textContent = message;
  lastReplyShown = "";
}
function connected() {
  return !!TOKEN && $("login").hidden;
}

function showReply(txt){
  if (!txt || txt === lastReplyShown) return;
  lastReplyShown = txt;
  const el = $("subtitle");
  el.innerHTML = '<span class="you">CYBER</span>' + escapeHtml(txt);
}
function showYou(txt){
  $("subtitle").innerHTML = '<span class="you">TUSI</span>' + escapeHtml(txt);
}
function escapeHtml(s){ return (s||"").replace(/[&<>"]/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[m])); }

/* ============================================================
   Send input through the real command pipeline
   ============================================================ */
async function sendText(text){
  text = (text||"").trim();
  if (!text) return;
  if (text.includes("[topic]") || text.includes("[subject]")) {
    showStatus("Replace the placeholder with what you want to search or create.");
    return;
  }
  showYou(text);
  $("composer").value = "";
  setState("THINKING");
  try{
    const r = await postJSON("/api/interact", { text });
    if (r && r.response) showReply(r.response);
  }catch(error){ showStatus(error.message); }
}

/* Local microphone is the primary input. Browser dictation only drafts text. */
let manualVoice = false;
async function talkNow() {
  if (!connected() || manualVoice) return;
  if (AV.state === "LISTENING") {
    showStatus("CYBER is already listening.");
    return;
  }
  manualVoice = true;
  $("localMicBtn").disabled = true;
  $("subtitle").textContent = "Opening the Windows microphone…";
  try {
    const result = await postJSON("/api/voice/test");
    if (result.transcript) showYou(result.transcript);
    if (result.response) showReply(result.response);
  } catch (error) {
    showStatus(error.message || "Could not use the Windows microphone.");
  } finally {
    manualVoice = false;
    $("localMicBtn").disabled = false;
    refresh().catch(() => {});
  }
}

let browserRecognition;
function browserDictation() {
  if (!connected() || browserRecognition) return;
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition) {
    $("voiceHint").textContent = "Browser dictation is unavailable here. Use Talk now for the Windows microphone.";
    return;
  }
  const recognition = new Recognition();
  browserRecognition = recognition;
  recognition.lang = "en-IN";
  recognition.onresult = event => {
    setChat(true);
    $("composer").value = event.results[0][0].transcript;
    $("voiceHint").textContent = "Review the draft, then use Send.";
  };
  recognition.onerror = () => {
    $("voiceHint").textContent = "Browser microphone unavailable. Talk now uses the Windows microphone.";
  };
  recognition.onend = () => {
    browserRecognition = null;
    $("micBtn").disabled = false;
  };
  try {
    recognition.start();
    $("micBtn").disabled = true;
  } catch (_) {
    browserRecognition = null;
    $("voiceHint").textContent = "Browser dictation could not start.";
  }
}

let browserVoiceIndex = -1;
function cycleBrowserVoice() {
  if (!connected() || !window.speechSynthesis) return;
  const voices = speechSynthesis.getVoices().filter(voice => voice.localService);
  if (AV.state === "SPEAKING" || AV.state === "LISTENING" || manualVoice) {
    showStatus("Wait until the current voice turn ends.");
    return;
  }
  if (!voices.length) {
    showStatus("No local browser voice is available.");
    return;
  }
  browserVoiceIndex = (browserVoiceIndex + 1) % voices.length;
  const voice = voices[browserVoiceIndex];
  const test = new SpeechSynthesisUtterance("CYBER browser voice check.");
  test.voice = voice;
  speechSynthesis.cancel();
  speechSynthesis.speak(test);
  showStatus("Browser voice: " + voice.name);
}

async function voiceAction(path) {
  if (!connected()) return;
  try {
    await postJSON(path);
    refresh().catch(() => {});
  } catch (error) {
    showStatus(error.message);
  }
}

/* ============================================================
   ENERGY ORB - canvas renderer
   Blue orbital display around an amber core, driven by the actual
   voice state (AV.state / AV.intensity / AV.pulse).
   ============================================================ */
const cv = $("c"), ctx = cv.getContext("2d");
let W=0,H=0,DPR=1, cx=0, cy=0, unit=1;
let globeLines=[], particles=[], rays=[], swirls=[];

function rand(a,b){ return a + Math.random()*(b-a); }
function gauss(){ return (Math.random()+Math.random()+Math.random()-1.5)/1.5; }

function rot3(x,y,z, yaw, pitch){
  const cy_=Math.cos(yaw), sy_=Math.sin(yaw);
  const x1 = x*cy_ + z*sy_, z1 = -x*sy_ + z*cy_;
  const cp=Math.cos(pitch), sp=Math.sin(pitch);
  return { x:x1, y:y*cp - z1*sp, z:y*sp + z1*cp };
}
function tilt(x,y,z, tx, tz){
  const ct=Math.cos(tx), st=Math.sin(tx);
  const y1 = y*ct - z*st, z1 = y*st + z*ct;
  const cz=Math.cos(tz), sz=Math.sin(tz);
  return { x: x*cz - y1*sz, y: x*sz + y1*cz, z: z1 };
}

function buildGlobeLines(){
  const lines=[], lats=9, longs=14, seg=48;
  for (let i=1;i<lats;i++){
    const phi=-Math.PI/2+Math.PI*i/lats, pts=[], c=Math.cos(phi);
    for (let j=0;j<=seg;j++){ const th=2*Math.PI*j/seg;
      pts.push({x:c*Math.cos(th), y:Math.sin(phi), z:c*Math.sin(th)}); }
    lines.push(pts);
  }
  for (let i=0;i<longs;i++){
    const th=Math.PI*i/longs, pts=[];
    for (let j=0;j<=seg;j++){ const phi=2*Math.PI*j/seg;
      pts.push({x:Math.cos(phi)*Math.cos(th), y:Math.sin(phi), z:Math.cos(phi)*Math.sin(th)}); }
    lines.push(pts);
  }
  return lines;
}

/* ~60% of particles ride three tilted orbital bands, the rest form a loose shell */
const BANDS = [ {tx:1.15, tz:0.35}, {tx:-0.55, tz:1.05}, {tx:0.25, tz:-1.25} ];
function buildParticles(){
  const a=[], N = (W*H > 1.4e6) ? 960 : 570;
  for (let i=0;i<N;i++){
    const banded = Math.random() < 0.6;
    const band = BANDS[i % BANDS.length];
    a.push({
      banded,
      tx: banded ? band.tx + gauss()*0.12 : rand(0, Math.PI*2),
      tz: banded ? band.tz + gauss()*0.12 : rand(0, Math.PI*2),
      th: rand(0, Math.PI*2),
      r:  banded ? 0.62 + Math.abs(gauss())*0.42 : 0.5 + Math.pow(Math.random(),1.6)*0.85,
      sp: (banded ? rand(0.18,0.42) : rand(0.04,0.16)) * (Math.random()<0.5?-1:1),
      sz: Math.random()<0.08 ? rand(1.6,2.4) : rand(0.6,1.4),
      ph: rand(0, Math.PI*2),
    });
  }
  return a;
}
function buildRays(){
  const a=[], n=16;
  for (let i=0;i<n;i++) a.push({ an: i/n*Math.PI*2 + rand(-0.12,0.12), len: rand(0.62,1.0), w: rand(1.2,2.6), ph: rand(0,7), sp: rand(0.8,2.2) });
  return a;
}
function buildSwirls(){
  return [
    { tx:1.05, tz:0.30, r:0.86, span:4.2, sp: 0.55, w:3.4, off:0 },
    { tx:-0.70, tz:1.10, r:0.74, span:3.4, sp:-0.75, w:2.4, off:2 },
    { tx:0.30, tz:-1.30, r:0.98, span:2.6, sp: 0.38, w:1.8, off:4 },
  ];
}

function layout(){
  const rect = cv.getBoundingClientRect();
  DPR = Math.min(window.devicePixelRatio||1, 2);
  W = rect.width; H = rect.height;
  cv.width = W*DPR; cv.height = H*DPR;
  ctx.setTransform(DPR,0,0,DPR,0,0);
  cx = W/2; cy = H*0.48;
  unit = Math.min(W*0.80, H*0.86);
  if (!globeLines.length) globeLines = buildGlobeLines();
  if (!rays.length) rays = buildRays();
  if (!swirls.length) swirls = buildSwirls();
  particles = buildParticles();
}

function stateColor(){
  switch(AV.state){
    case "CONVERSATION":
    case "LISTENING": return [86,215,249];
    case "THINKING":  return [124,155,252];
    case "SPEAKING":  return [101,207,252];
    case "ERROR":     return [234,97,109];
    default:          return {cyan: [55,142,193], amber: [202,141,69], red: [193,79,91]}[AV.theme] || [55,142,193];
  }
}
function rgba(c,a){ return "rgba("+c[0]+","+c[1]+","+c[2]+","+a+")"; }

let t0 = performance.now();
let spin = 0;
let lastPaintedState = null;
let lastPaintedWidth = 0, lastPaintedHeight = 0;
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");
function frame(now){
  const still = reduceMotion.matches;
  const appearance = [AV.state, AV.theme, AV.reactor].join("/");
  if (still && lastPaintedState === appearance && lastPaintedWidth === W && lastPaintedHeight === H) {
    requestAnimationFrame(frame);
    return;
  }
  lastPaintedState = appearance;
  lastPaintedWidth = W;
  lastPaintedHeight = H;
  const dt = still ? 0 : Math.min(0.05,(now-t0)/1000); t0=now;
  const time = still ? 0 : now/1000;
  const target = ({STANDBY:0.25, CONVERSATION:0.55, LISTENING:0.6, THINKING:0.8, SPEAKING:1.0, ERROR:0.5})[AV.state] ?? 0.25;
  AV.intensity += (target - AV.intensity) * (still ? 1 : Math.min(1, dt*3.2));
  AV.pulse *= Math.pow(0.12, dt);
  const speed = ({STANDBY:0.35, CONVERSATION:0.55, LISTENING:0.6, THINKING:1.6, SPEAKING:0.9, ERROR:0.25})[AV.state] ?? 0.35;
  const spinMultiplier = ({slow: 0.45, normal: 1, fast: 1.65})[AV.speed];
  spin += dt * speed * spinMultiplier;
  const voice = AV.audioLevel;
  const breathe = 0.5 + 0.5*Math.sin(time*1.4);

  ctx.clearRect(0,0,W,H);
  ctx.globalCompositeOperation = "lighter";
  const col = stateColor();
  if (AV.reactor !== "wire") {
    drawParticles(col, time, dt);
    drawRays(col, time, voice);
    drawSwirls(col, time);
  }
  if (AV.reactor !== "ring") drawGlobe(col, voice);
  drawReticle(col);
  drawCore(breathe, voice);
  drawPulse(col);
  ctx.globalCompositeOperation = "source-over";
  requestAnimationFrame(frame);
}

function drawGlobe(col, voice){
  const R = unit*0.27*(1 + voice*0.04 + AV.pulse*0.04);
  const yaw = spin*0.6, pitch = 0.42;
  ctx.lineWidth = 1;
  const k = 0.55 + AV.intensity*0.45;
  for (const line of globeLines){
    let prev=null;
    for (const p of line){
      const q = rot3(p.x,p.y,p.z, yaw, pitch);
      const pt = { x:cx+q.x*R, y:cy+q.y*R, d:(q.z+1)/2 };
      if (prev){
        ctx.strokeStyle = rgba(col, (0.06 + 0.5*(prev.d+pt.d)/2) * k);
        ctx.beginPath(); ctx.moveTo(prev.x,prev.y); ctx.lineTo(pt.x,pt.y); ctx.stroke();
      }
      prev = pt;
    }
  }
}

function drawRays(col, time, voice){
  const base = unit*0.6, rotA = spin*0.18;
  for (const r of rays){
    const flick = 0.75 + 0.25*Math.sin(time*r.sp + r.ph);
    const len = base * r.len * flick * (0.85 + AV.intensity*0.2 + voice*0.25);
    const an = r.an + rotA;
    const x2 = cx + Math.cos(an)*len, y2 = cy + Math.sin(an)*len;
    const g = ctx.createLinearGradient(cx,cy,x2,y2);
    g.addColorStop(0, "rgba(164, 227, 255, 0.42)");
    g.addColorStop(0.35, rgba(col, 0.55*(0.6+AV.intensity*0.4)));
    g.addColorStop(1, rgba(col, 0));
    ctx.strokeStyle = g; ctx.lineWidth = r.w*(0.8+voice*0.6);
    ctx.beginPath(); ctx.moveTo(cx,cy); ctx.lineTo(x2,y2); ctx.stroke();
  }
}

function drawSwirls(col, time){
  ctx.lineCap = "round";
  for (const s of swirls){
    const R = unit*0.5*s.r;
    const start = s.off + time*s.sp*(0.6 + AV.intensity*0.8);
    const n = 70;
    let prev = null;
    for (let i=0;i<=n;i++){
      const f = i/n, th = start + f*s.span;
      const q = tilt(Math.cos(th), 0, Math.sin(th), s.tx, s.tz);
      const pt = { x:cx+q.x*R, y:cy+q.y*R, d:(q.z+1)/2 };
      if (prev){
        const a = Math.sin(f*Math.PI) * (0.25 + 0.6*pt.d) * (0.5 + AV.intensity*0.5);
        ctx.strokeStyle = rgba(col, a);
        ctx.lineWidth = s.w*(0.5 + pt.d);
        ctx.beginPath(); ctx.moveTo(prev.x,prev.y); ctx.lineTo(pt.x,pt.y); ctx.stroke();
      }
      prev = pt;
    }
  }
  ctx.lineCap = "butt";
}

function drawParticles(col, time, dt){
  const half = unit*0.5, drive = 0.6 + AV.intensity*0.9;
  const k = 0.45 + AV.intensity*0.55;
  for (const p of particles){
    p.th += p.sp*dt*drive;
    const y0 = p.banded ? 0 : Math.sin(p.ph + p.th*0.5)*p.r*0.55;
    const q = tilt(Math.cos(p.th)*p.r, y0, Math.sin(p.th)*p.r, p.tx, p.tz);
    const d = Math.max(0, Math.min(1, (q.z/p.r + 1)/2));
    const tw = 0.6 + 0.4*Math.sin(time*2 + p.ph);
    ctx.fillStyle = rgba(col, Math.min(1,(0.3 + 0.7*d) * tw * k * 1.4));
    const s2 = p.sz*(0.7 + d*0.6);
    ctx.fillRect(cx + q.x*half - s2/2, cy + q.y*half - s2/2, s2, s2);
  }
}

function drawReticle(col){
  const radius = unit * 0.365;
  const step = Math.PI / 30;
  ctx.save();
  ctx.translate(cx, cy);
  ctx.strokeStyle = rgba(col, 0.3 + AV.intensity * 0.28);
  ctx.lineWidth = 1;

  ctx.beginPath();
  for (let tick = 0; tick < 60; tick++) {
    const angle = tick * step;
    const outer = radius + (tick % 5 === 0 ? unit * 0.021 : unit * 0.009);
    const x = Math.cos(angle), y = Math.sin(angle);
    ctx.moveTo(x * radius, y * radius);
    ctx.lineTo(x * outer, y * outer);
  }
  ctx.stroke();

  ctx.rotate(spin * 0.09);
  for (let quadrant = 0; quadrant < 4; quadrant++) {
    const angle = quadrant * Math.PI / 2;
    ctx.beginPath();
    ctx.arc(0, 0, radius * 0.935, angle + 0.09, angle + 1.42);
    ctx.stroke();
  }
  ctx.restore();
}

function drawCore(breathe, voice){
  const rad = unit * 0.075 * (1 + 0.07 * breathe + 0.18 * voice + AV.intensity * 0.10);
  const amber = [255, 176, 75];
  const glow = ctx.createRadialGradient(cx, cy, 0, cx, cy, rad * 3.6);
  glow.addColorStop(0, rgba(amber, 0.4 + AV.intensity * 0.3));
  glow.addColorStop(0.37, rgba(amber, 0.14));
  glow.addColorStop(1, rgba(amber, 0));
  ctx.fillStyle = glow;
  ctx.beginPath();
  ctx.arc(cx, cy, rad * 3.6, 0, Math.PI * 2);
  ctx.fill();

  ctx.save();
  ctx.translate(cx, cy);
  ctx.rotate(-spin * 0.22);
  ctx.lineWidth = Math.max(1, unit * 0.003);
  ctx.strokeStyle = rgba(amber, 0.7 + AV.intensity * 0.27);
  for (let segment = 0; segment < 6; segment++) {
    const angle = segment * Math.PI / 3;
    ctx.beginPath();
    ctx.arc(0, 0, rad * 1.1, angle + 0.08, angle + 0.82);
    ctx.stroke();
  }
  ctx.lineWidth *= 0.55;
  ctx.strokeStyle = rgba(amber, 0.62);
  ctx.beginPath();
  ctx.arc(0, 0, rad * 0.82, 0, Math.PI * 2);
  ctx.stroke();

  const nucleus = ctx.createRadialGradient(0, 0, 0, 0, 0, rad * 0.72);
  nucleus.addColorStop(0, "#fffcdf");
  nucleus.addColorStop(0.25, rgba(amber, 0.9));
  nucleus.addColorStop(1, rgba(amber, 0));
  ctx.fillStyle = nucleus;
  ctx.beginPath();
  ctx.arc(0, 0, rad * 0.72, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
}

function drawPulse(col){
  if (AV.pulse<=0.02) return;
  ctx.strokeStyle = rgba(col, AV.pulse*0.35); ctx.lineWidth = 2;
  const pr = unit*0.2 + (1-AV.pulse)*unit*0.5;
  ctx.beginPath(); ctx.arc(cx,cy,pr,0,7); ctx.stroke();
}

/* ============================================================
   Controls wiring
   ============================================================ */
async function streamSpeech(controller){
  const pose = $("speechPose");
  while (!controller.signal.aborted) {
    try {
      const res = await fetch("/api/avatar/speech", {
        signal: controller.signal,
        headers: {Authorization: "Bearer " + TOKEN},
      });
      if (res.status === 401) return;
      if (!res.ok || !res.body) throw new Error("Speech stream unavailable");
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffer = "";
      while (true) {
        const {value, done} = await reader.read();
        if (done || controller.signal.aborted) break;
        const lines = (buffer + value).split("\n");
        buffer = lines.pop();
        if (lines.length) {
          AV.audioLevel = Number(lines.at(-1)) || 0;
          pose.style.opacity = AV.audioLevel;
          window.CyberVoiceFX?.level(AV.audioLevel);
        }
      }
    } catch (_) {
      // Restore the closed mouth if the dashboard connection drops.
    } finally {
      if (!controller.signal.aborted) {
        AV.audioLevel = 0;
        pose.style.opacity = 0;
      }
    }
    if (!controller.signal.aborted) await new Promise(resolve => setTimeout(resolve, 1000));
  }
}

function startPolling(){
  if (timer || document.hidden) return;
  timer = setInterval(()=>refresh().catch(()=>{}), POLL_MS);
  speechStream = new AbortController();
  streamSpeech(speechStream);
}
function stopPolling(){
  clearInterval(timer);
  timer = null;
  speechStream?.abort();
  speechStream = null;
  AV.audioLevel = 0;
  $("speechPose").style.opacity = 0;
}

$("sendBtn").addEventListener("click", ()=> sendText($("composer").value));
$("composer").addEventListener("keydown", e=>{ if(e.key==="Enter") sendText($("composer").value); });
$("localMicBtn").addEventListener("click", talkNow);
$("micBtn").addEventListener("click", browserDictation);
$("browserVoiceBtn").addEventListener("click", cycleBrowserVoice);
$("mediaPreview").addEventListener("click", () => {
  if (!mediaUrl) return;
  $("mediaImage").src = mediaUrl;
  $("mediaTitleFull").textContent = $("mediaTitle").textContent;
  $("mediaDialog").showModal();
});
$("mediaClose").addEventListener("click", () => $("mediaDialog").close());
$("wakePill").addEventListener("click", () => {
  const on = $("wakePill").classList.contains("on");
  voiceAction(on ? "/api/wakeword/stop" : "/api/wakeword/start");
});
$("stopPill").addEventListener("click", () => voiceAction("/api/voice/interrupt"));
$("standbyBtn").addEventListener("click", () => voiceAction("/api/voice/standby"));
$("soundBtn").addEventListener("click", () => voiceAction("/api/voice/sound-check"));
$("navDiagnostics").addEventListener("click", () => changeHud({diagnostics: $("voiceTools").hidden}));
$("themePicker").addEventListener("change", event => changeHud({theme: event.target.value}));
$("reactorPicker").addEventListener("change", event => changeHud({reactor: event.target.value}));
$("sizePicker").addEventListener("change", event => changeHud({size: event.target.value}));
$("speedPicker").addEventListener("change", event => changeHud({speed: event.target.value}));
$("reactorVisible").addEventListener("change", event => changeHud({reactor_visible: event.target.checked}));
$("orbitPreview").addEventListener("change", event => changeHud({orbit: event.target.checked}));
document.querySelectorAll("[data-command]").forEach(button => {
  button.addEventListener("click", () => {
    const field = $("composer");
    field.value = button.dataset.command;
    field.focus();
    const placeholder = field.value.match(/\[[^\]]+\]/);
    if (placeholder) field.setSelectionRange(placeholder.index, placeholder.index + placeholder[0].length);
  });
});
document.addEventListener("keydown", event => {
  if (event.repeat || event.altKey || event.ctrlKey || event.metaKey || !connected() || $("mediaDialog").open) return;
  if (event.key === "Escape") {
    event.preventDefault();
    voiceAction("/api/voice/standby");
    return;
  }
  if (event.target.closest("input, textarea, select, button, a, [contenteditable]")) return;
  if (event.code === "Space") {
    event.preventDefault();
    talkNow();
  } else if (event.key.toLowerCase() === "d") {
    changeHud({diagnostics: $("voiceTools").hidden});
  } else if (event.key.toLowerCase() === "t") {
    voiceAction("/api/voice/sound-check");
  } else if (event.key.toLowerCase() === "v") {
    cycleBrowserVoice();
  }
});

/* top nav: Chat shows the composer + readiness checks */
function setChat(open){
  document.body.classList.toggle("chat-open", open);
  $("navChat").classList.toggle("on", open);
  $("navChat").setAttribute("aria-expanded", open);
  $("navHome").classList.toggle("on", !open);
  try{ localStorage.setItem("cyber_av_chat", open?"1":"0"); }catch(_){}
  if (open && $("composer")) setTimeout(()=>$("composer").focus(), 50);
}
$("navChat").addEventListener("click", ()=> setChat(!document.body.classList.contains("chat-open")));
$("navHome").addEventListener("click", e=>{ e.preventDefault(); setChat(false); });
let _chat=false; try{ _chat = localStorage.getItem("cyber_av_chat")==="1"; }catch(_){}
setChat(_chat);

/* login */
function connect(){
  const v = $("tokenInput").value.trim();
  if(!v){ $("loginErr").textContent="Token required."; return; }
  TOKEN = v; localStorage.setItem("cyber_token", v);
  $("loginErr").textContent="";
  refresh().then(()=>{ $("login").setAttribute("hidden",""); startPolling(); })
           .catch(()=>{ $("loginErr").textContent="Token rejected."; });
}
$("connectBtn").addEventListener("click", connect);
$("tokenInput").addEventListener("keydown", e=>{ if(e.key==="Enter") connect(); });

document.addEventListener("visibilitychange", ()=>{
  if (document.hidden) stopPolling();
  else if (TOKEN) { refresh().catch(()=>{}); startPolling(); }
});

/* boot */
window.addEventListener("resize", layout);
layout();
requestAnimationFrame(frame);
document.body.dataset.effect = "scan";
setTimeout(() => delete document.body.dataset.effect, 900);
setState("STANDBY");
if (TOKEN){
  refresh().then(()=>startPolling()).catch(()=>{ $("login").removeAttribute("hidden"); });
} else {
  $("login").removeAttribute("hidden");
}
