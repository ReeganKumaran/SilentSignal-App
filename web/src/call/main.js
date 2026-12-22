// The nurse's phone: rings when the live bed's alert calls this person. The server's one-second tick is the
// only source of truth for "is this alert still waiting"; this page never decides that by itself.
import "./call.css";
import * as audio from "./audio.js";
import { openLink, send } from "./link.js";

const RING_S = 30;
const TEXT_WAIT_S = 4;
const ROLES = { nurse_1: "Nurse 1", nurse_2: "Nurse 2", guardian: "Guardian" };
const $ = (id) => document.getElementById(id);
const store = {
  get: (k) => { try { return localStorage.getItem(`call.${k}`); } catch { return null; } },
  set: (k, v) => { try { localStorage.setItem(`call.${k}`, v); } catch { /* private mode */ } },
};

const S = {
  screen: "setup", duty: false, role: "nurse_1", lang: "en",
  live: false, downSince: Date.now(), warnedAt: 0, soundOk: true,
  simulate: false, bed: "04", state: null,   // the live bed's state machine snapshot
  acks: new Map(),                           // incident -> who and how
  texts: [],                                 // nurse_reason texts, oldest first
  tracked: null,                             // the active alert that called this person
  call: null,
  handled: new Map(),                        // incident+role -> declined | missed | answered
  note: "", outbox: [],
};
const key = (incident) => `${incident} ${S.role}`;

// ---------- server ----------
function learn(e) {
  if (e.bed !== S.bed) return; // simulated ward beds never call anyone
  if (e.type === "acknowledged") S.acks.set(e.incident_id, e);
  else if (e.type === "action" && e.action === "nurse_reason" && e.text) S.texts = [...S.texts, e].slice(-20);
}

openLink({
  onStatus(live) {
    S.live = live;
    if (!live) S.downSince = Date.now();
    render();
  },
  onHello(m) {
    S.simulate = m.simulate;
    S.bed = m.live_bed;
    S.texts = [];
    m.events.forEach(learn);
    for (const [k, v] of S.handled) if (v === "missed") S.handled.delete(k); // was away: ring again
    if (S.duty && S.simulate && S.bed === "04") audio.loadClips();
  },
  onEvent(e) {
    learn(e);
    if (e.type === "acknowledged" && S.tracked?.incident === e.incident_id) settle();
    render();
  },
  onTick(m) {
    S.state = m.live.state;
    sync();
    flush();
    render();
  },
});

const waiting = () => {
  const st = S.state;
  return !!st && ["ALERT", "ESCALATED"].includes(st.state) && !S.acks.has(st.incident_id);
};

function sync() {
  const st = S.state;
  if (S.tracked && !(waiting() && st.incident_id === S.tracked.incident)) settle();
  if (!S.duty || !waiting() || !st.contacted.includes(S.role)) return;
  S.tracked = { incident: st.incident_id, alertT: st.alert_t, reasons: st.alert_reasons || [] };
  if (S.call || S.handled.has(key(st.incident_id))) return;
  S.call = { incident: st.incident_id, ringAt: Date.now() };
  S.note = "";
  show("ringing");
  audio.stopVoice();
  audio.startRing();
  report("ringing");
}

/** The tracked alert is no longer waiting. Say why: acknowledged by someone, or lost by a server restart. */
function settle() {
  const { incident } = S.tracked;
  const ack = S.acks.get(incident);
  const call = S.call;
  if (call?.sent && ack?.channel === "phone" && ack.by === ROLES[S.role]) return confirmed();
  S.tracked = null;
  S.call = null;
  audio.stopRing();
  if (ack || (S.state?.incident_id === incident && S.state.ack_t)) {
    const text = ack ? `${cap(ack.by)} acknowledged it${VIA[ack.channel] || ""}.` : "Someone acknowledged it on another device.";
    if (!call) { S.note = `Bed ${S.bed} alert closed. ${text}`; return; }
    audio.stopVoice();
    audio.hangupTone();
    end("good", "Call ended", "Already acknowledged", `${text} Nothing more to do on this phone.`, 8);
  } else {
    audio.stopVoice();
    audio.warning();
    end("bad", "Call ended", `Check Bed ${S.bed} now`,
        "SilentSignal restarted and lost this alert. Nobody acknowledged it.");
  }
}
const VIA = { dashboard: " on the dashboard", telegram: " in Telegram", phone: " by phone" };
const cap = (s) => (!s || s.startsWith("nurse (") ? "A nurse" : s); // "nurse (dashboard)" is the server's default name

/** Tell the dashboard timeline what happened; kept and sent again if the network is down. */
function report(status, incident = S.call.incident) {
  S.outbox.push({ incident_id: incident, person: S.role, status });
  flush();
}
let flushing = false;
async function flush() {
  if (flushing) return;
  flushing = true;
  while (S.outbox.length) {
    const code = await send(`/api/beds/${S.bed}/phone`, S.outbox[0]);
    if (code === 0 || code >= 500) break; // try again on the next tick
    S.outbox.shift();
  }
  flushing = false;
}

// ---------- call ----------
function text() {
  const a = S.tracked;
  if (!a) return S.call?.text || "";
  const t = S.texts.find((e) => e.t >= a.alertT);
  return t?.text || "";
}
const fallbackText = () => `Bed ${S.bed}: ${(S.tracked?.reasons || []).join(", ") || "signs of discomfort"}.`;
const hasClip = () => S.simulate && S.bed === "04";

const voice = (label) => (s) => {
  if (!S.call) return;
  S.call.voice = { playing: label, ended: "", failed: "No voice on this phone. Please read:" }[s];
  render();
};

function answer() {
  const call = S.call;
  audio.unlock();
  audio.stopRing();
  S.handled.set(key(call.incident), "answered");
  call.answeredAt = Date.now();
  report("answered");
  show("call");
  say();
}

/** Runs inside the tap, because iOS is most reliable there. */
function say() {
  const call = S.call;
  if (hasClip()) {
    call.voice = "Connecting…";
    return audio.playClip(S.lang, (s) => (s === "failed" ? sayText() : voice("Recorded demo voice · ElevenLabs")(s)));
  }
  sayText();
}

function sayText() {
  const call = S.call;
  const started = Date.now();
  call.voice = "Connecting…";
  audio.speak(`This is SilentSignal. Bed ${S.bed} needs a check.`, voice("SilentSignal is speaking"));
  const next = () => { // Gemini may still be writing the sentence when the nurse answers
    if (S.call !== call || call.busy) return;
    if (!text() && Date.now() - started < TEXT_WAIT_S * 1000) return setTimeout(next, 200);
    audio.speak(`${text() || fallbackText()} Please tap Acknowledge if you are going.`, voice("SilentSignal is speaking"), true);
  };
  next();
}

async function acknowledge() {
  const call = S.call;
  audio.unlock();
  audio.stopVoice();
  call.sent = true;
  call.busy = true;
  call.error = call.voice = "";
  render();
  const code = await send(`/api/beds/${S.bed}/ack`, { incident_id: call.incident, by: ROLES[S.role], channel: "phone" });
  if (S.call !== call || call.ok) return;
  call.busy = false;
  if (code === 200) return confirmed();
  if (code === 409) call.error = "This alert is no longer waiting. Checking who took it…"; // the next tick settles it
  else {
    call.error = "Not sent. The alert is still active. Tap Acknowledge again, or go to the bed.";
    audio.warning();
  }
  render();
}

function confirmed() {
  const call = S.call;
  if (call.ok) return;
  call.ok = true;
  if (!S.acks.has(call.incident)) S.acks.set(call.incident, { by: ROLES[S.role], channel: "phone" });
  S.tracked = null;
  S.call = null;
  const at = Date.now();
  end("good", "Thank you", `Bed ${S.bed} acknowledged`, `Recorded for ${ROLES[S.role]}. No one else will be called.`, 10);
  const mine = S.ended;
  audio.speak(`Thank you. Bed ${S.bed} is acknowledged. Goodbye.`, (s) => {
    if (s === "playing") return;
    setTimeout(() => { if (S.ended === mine) { audio.hangupTone(); closeEnded(); } }, Math.max(600, at + 4000 - Date.now()));
  });
}

function leave(how) { // declined, missed or hung up: the alert itself is untouched
  audio.stopRing();
  audio.stopVoice();
  S.handled.set(key(S.call.incident), how);
  if (how !== "answered") report(how);
  S.call = null;
  S.note = { missed: "You missed a call.", declined: "You declined the call.", answered: "" }[how];
  show("duty");
}

function end(tone, label, title, body, seconds = 0) {
  S.ended = { tone, label, title, body, until: seconds ? Date.now() + seconds * 1000 : Infinity };
  show("ended");
}
function closeEnded() {
  S.note = S.ended.tone === "good" ? `Last alert: ${S.ended.title.toLowerCase().replace("bed", "Bed")}.` : "";
  S.ended = null;
  show("duty");
}

// ---------- screen ----------
function show(screen) {
  S.screen = screen;
  render();
}

function set(el, t) { if (el.textContent !== t) el.textContent = t; }

function render() {
  document.body.dataset.screen = S.screen;
  document.body.dataset.tone = S.ended?.tone || "";
  const down = Math.round((Date.now() - S.downSince) / 1000);
  const link = $("link");
  const lost = !S.live && down >= 2;
  link.className = `strip ${S.live ? "live" : lost ? "down" : ""}`;
  set($("link-text"), S.live ? "Connected to SilentSignal" : !lost ? "Connecting…"
    : S.duty && S.screen === "duty" ? "Not connected. This phone cannot ring. Reconnecting…"
      : "Not connected to SilentSignal. Reconnecting…");
  set($("link-age"), lost ? `${down} s` : ""); // on its own, or a screen reader would repeat the line every second
  $("sound").hidden = !S.duty || S.soundOk;
  $("langs").hidden = !hasClip();
  document.querySelectorAll(".bed").forEach((el) => set(el, `Bed ${S.bed}`));
  document.querySelectorAll(".to").forEach((el) => set(el, `Calling ${ROLES[S.role]}`));

  if (S.screen === "duty") {
    set($("duty-role"), ROLES[S.role]);
    const st = S.state;
    const mine = S.live && waiting() && st.contacted.includes(S.role);
    $("open").hidden = !mine;
    set($("duty-state"), !S.live ? "Waiting for the connection. Go to the dashboard if this lasts."
      : mine ? `${S.note} Bed ${S.bed} is still alerting and nobody has acknowledged it.`.trim()
        : waiting() ? `Bed ${S.bed} is alerting. ${ROLES[st.contacted.at(-1)] || "Someone else"} was called first.`
          : `Watching Bed ${S.bed}. ${S.note || "No alert."}`);
  } else if (S.screen === "call" && S.call) {
    const s = Math.floor((Date.now() - S.call.answeredAt) / 1000);
    set($("timer"), `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`);
    set($("voice"), S.call.voice || "What SilentSignal saw");
    set($("text"), text() || fallbackText());
    set($("error"), S.call.error || "");
    set($("ack"), S.call.busy ? "Sending…" : "Acknowledge");
    $("ack").disabled = !!S.call.busy;
    $("clips").hidden = !hasClip();
    $("again").hidden = hasClip();
    $("clips").querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.lang === S.lang));
  } else if (S.screen === "ended") {
    set($("end-label"), S.ended.label);
    set($("end-title"), S.ended.title);
    set($("end-text"), S.ended.body);
  }
}

setInterval(() => {
  const now = Date.now();
  if (S.duty) {
    S.soundOk = audio.soundOk();
    if (S.screen === "ringing" && now - S.call.ringAt > RING_S * 1000) leave("missed");
    if (S.screen === "ended" && now > S.ended.until) closeEnded();
    // a silent dead phone is the worst failure: beep when the connection is gone, then every 30 s
    if (!S.live && now - S.downSince > 5000 && now - S.warnedAt > 30000 && S.screen === "duty") {
      S.warnedAt = now;
      audio.warning();
    }
  }
  render();
}, 1000);

// ---------- taps ----------
function pick(name, value) {
  const el = document.querySelector(`input[name="${name}"][value="${value}"]`);
  if (!el) return;
  el.checked = true;
  S[name] = value;
}
for (const name of ["role", "lang"]) {
  pick(name, store.get(name));
  document.querySelectorAll(`input[name="${name}"]`).forEach((el) => el.addEventListener("change", () => {
    S[name] = el.value;
    store.set(name, el.value);
  }));
}
$("go").onclick = () => {
  audio.unlock();
  audio.chime();
  S.duty = true;
  S.soundOk = true;
  S.note = "";
  navigator.wakeLock?.request("screen").catch(() => {}); // only exists on HTTPS
  if (hasClip()) audio.loadClips();
  show("duty");
  if (S.live) sync();
};
$("off").onclick = () => {
  S.duty = false;
  S.tracked = null;
  clearTimeout(testing);
  audio.stopRing();
  show("setup");
};
let testing = null;
$("test").onclick = () => {
  audio.unlock();
  clearTimeout(testing);
  if (audio.isRinging()) return audio.stopRing();
  audio.startRing();
  testing = setTimeout(() => S.screen !== "ringing" && audio.stopRing(), 3200);
};
$("sound").onclick = () => { audio.unlock(); S.soundOk = true; render(); };
$("answer").onclick = answer;
$("decline").onclick = () => leave("declined");
$("hangup").onclick = () => leave("answered");
$("ack").onclick = acknowledge;
$("again").onclick = () => { audio.unlock(); say(); };
$("open").onclick = () => {
  if (!S.tracked) return;
  S.call = { incident: S.tracked.incident, ringAt: Date.now() };
  answer();
};
$("clips").onclick = (e) => {
  const lang = e.target.dataset.lang;
  if (!lang || !S.call) return;
  pick("lang", lang);
  store.set("lang", lang);
  audio.unlock();
  say();
  render();
};
$("done").onclick = () => { audio.stopVoice(); closeEnded(); };
render();
