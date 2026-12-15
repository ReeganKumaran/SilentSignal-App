// Everything that makes noise. iOS only allows it after a tap, so unlock() runs inside every tap.
let ctx = null;
let ring = null;       // looping ringtone source
let lastClock = -1;
let speechPrimed = false;
let speaking = 0;      // token: a newer voice cancels the callbacks of an older one
let keep = [];         // Safari drops utterances that nothing references
const clip = new Audio();
clip.preload = "auto";
const clips = {};      // language -> blob URL, loaded when going on duty so a bad network can't stop the voice

export function unlock() {
  try { if (navigator.audioSession) navigator.audioSession.type = "playback"; } catch { /* older iOS */ }
  const AC = window.AudioContext || window.webkitAudioContext;
  if (AC && ctx?.state !== "running") {
    const wasRinging = !!ring;
    stopRing();
    try { ctx?.close(); } catch { /* already closed */ }
    ctx = new AC();
    lastClock = -1;
    ctx.resume?.();
    if (wasRinging) startRing();
  }
  if (!speechPrimed && window.speechSynthesis) {
    const u = new SpeechSynthesisUtterance(" ");
    u.volume = 0;
    keep = [u];
    speechSynthesis.speak(u);
    speechPrimed = true;
  }
}

/** Is the sound really running? Call about once a second: the audio clock must have moved. */
export function soundOk() {
  if (!ctx) return false;
  const moved = ctx.currentTime !== lastClock;
  lastClock = ctx.currentTime;
  if (ctx.state === "running" && moved) return true;
  ctx.resume?.().catch?.(() => {});
  return false;
}

/** notes: [start s, frequency Hz, length s, loudness] */
function render(seconds, notes) {
  const rate = ctx.sampleRate;
  const buf = ctx.createBuffer(1, Math.round(seconds * rate), rate);
  const out = buf.getChannelData(0);
  for (const [at, hz, len, vol] of notes) {
    const from = Math.round(at * rate);
    const n = Math.min(Math.round(len * rate), out.length - from);
    for (let i = 0; i < n; i++) {
      const t = i / rate;
      const env = Math.min(1, t / 0.008) * Math.exp((-4 * t) / len) * Math.min(1, (len - t) / 0.02);
      const w = 2 * Math.PI * hz * t;
      out[from + i] += vol * env * (Math.sin(w) + 0.45 * Math.sin(2 * w) + 0.2 * Math.sin(3 * w));
    }
  }
  return buf;
}

function play(buf, loop = false) {
  const src = ctx.createBufferSource();
  src.buffer = buf;
  src.loop = loop;
  src.connect(ctx.destination);
  src.start();
  return src;
}

// SilentSignal's own ringtone: a heartbeat (two short beats), then a rising three-note question, twice
const BEAT = (t) => [[t, 392, 0.16, 0.5], [t + 0.2, 392, 0.22, 0.5], [t + 0.5, 587, 0.2, 0.5], [t + 0.68, 740, 0.2, 0.5], [t + 0.86, 880, 0.5, 0.55]];

export function startRing() {
  if (!ctx || ring) return;
  ring = play(render(3.2, [...BEAT(0), ...BEAT(1.35)]), true);
  navigator.vibrate?.([400, 200, 400]); // not on iPhone
}

export function stopRing() {
  try { ring?.stop(); } catch { /* not started */ }
  ring = null;
  navigator.vibrate?.(0);
}

export const isRinging = () => !!ring;
export const chime = () => ctx && play(render(0.8, [[0, 587, 0.25, 0.35], [0.16, 880, 0.55, 0.35]]));
export const hangupTone = () => ctx && play(render(0.8, [[0, 587, 0.25, 0.35], [0.2, 392, 0.5, 0.35]]));
export const warning = () => ctx && play(render(1, [[0, 330, 0.3, 0.6], [0.35, 330, 0.3, 0.6], [0.7, 262, 0.3, 0.6]]));

export function loadClips() {
  for (const lang of ["en", "hi", "ta"]) {
    if (clips[lang]) continue;
    fetch(`/alert-voices/bed04-${lang}.mp3`)
      .then((r) => (r.ok ? r.blob() : Promise.reject()))
      .then((b) => { clips[lang] = URL.createObjectURL(b); })
      .catch(() => {});
  }
}

export function stopVoice() {
  speaking += 1;
  clip.pause();
  if (window.speechSynthesis && (speechSynthesis.speaking || speechSynthesis.pending)) speechSynthesis.cancel();
}

/** Recorded demo voice. `status` gets "playing", "ended" or "failed" once each. */
export function playClip(lang, status) {
  stopVoice();
  const mine = speaking;
  let failed = false;
  const tell = (s) => {
    if (mine !== speaking || failed) return;
    failed = s === "failed";
    status(s);
  };
  clip.src = clips[lang] || `/alert-voices/bed04-${lang}.mp3`;
  clip.onended = () => tell("ended");
  clip.play().then(() => tell("playing"), () => tell("failed"));
  setTimeout(() => { // loading for ever is as bad as failing
    if (mine !== speaking || clip.currentTime > 0) return;
    clip.pause();
    tell("failed");
  }, 2500);
}

/** Browser voice. "failed" when it does not start within 3 s, which happens on iOS. */
export function speak(text, status, more = false) {
  if (!more) stopVoice();
  const mine = speaking;
  let state = "";
  const tell = (s) => {
    if (mine !== speaking || state === "ended" || state === "failed" || state === s) return;
    state = s;
    status(s);
  };
  if (!window.speechSynthesis) return void setTimeout(() => tell("failed"));
  const u = new SpeechSynthesisUtterance(spoken(text));
  u.lang = "en-US";
  u.rate = 0.95;
  u.onstart = () => tell("playing");
  u.onend = () => tell("ended");
  u.onerror = () => tell("failed");
  keep = [...keep.slice(-3), u];
  speechSynthesis.speak(u);
  const t0 = Date.now();
  const wait = setInterval(() => {
    if (state || mine !== speaking) return clearInterval(wait);
    if (speechSynthesis.speaking && more) return; // still reading the sentence before this one
    if (Date.now() - t0 > 3000) { clearInterval(wait); tell("failed"); }
  }, 250);
}

/** "Bed 04: grimace + groaning for 15 s" reads badly aloud; the screen keeps the original. */
function spoken(text) {
  return text.replace(/ \([^()]*(\([^()]*\)[^()]*)*\)/g, "").replace(/\bBed 0+(\d)/g, "Bed $1").replace(/ \+ /g, ", ").replace(/(\d) s\b/g, "$1 seconds")
    .replace(/(\d) min\b/g, "$1 minutes").replace(/\bHR\b/g, "heart rate").replace(/\bbpm\b/g, "beats per minute")
    .replace(/(\d)\s?\/\s?(\d)/g, "$1 out of $2");
}
