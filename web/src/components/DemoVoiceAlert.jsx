import { useCallback, useEffect, useRef, useState } from "react";

const VOICES = {
  en: "English · Brian",
  hi: "हिन्दी (Hindi) · Usha",
  ta: "தமிழ் (Tamil) · Jez",
};
const VOICE_ORDER = ["en", "hi", "ta"];

export default function DemoVoiceAlert({ incident, alerting }) {
  const [voice, setVoice] = useState("en");
  const [enabled, setEnabled] = useState(false);
  const [status, setStatus] = useState("");
  const [playingAll, setPlayingAll] = useState(false);
  const player = useRef(null);
  const lastIncident = useRef(null);
  const playback = useRef(0);
  const voiceIndex = useRef(null);

  const resetSequence = useCallback(() => {
    voiceIndex.current = null;
    setPlayingAll(false);
  }, []);

  const play = useCallback(async (language) => {
    const audio = player.current;
    const attempt = ++playback.current;
    audio.src = `/alert-voices/bed04-${language}.mp3`;
    try {
      await audio.play();
      if (attempt === playback.current) setStatus(`Voice playing · ${VOICES[language]}`);
    } catch (error) {
      if (attempt !== playback.current) return;
      resetSequence();
      setStatus(error.name === "NotAllowedError"
        ? "Browser blocked playback. Click Play voice or Play All Voices to try again."
        : "Voice clip unavailable. The check request is still visible on the dashboard.");
    }
  }, [resetSequence]);

  useEffect(() => {
    if (!enabled || !alerting || !incident || incident === lastIncident.current) return;
    lastIncident.current = incident;
    if (voiceIndex.current === null) void play(voice);
  }, [enabled, alerting, incident, play, voice]);

  function stop(message) {
    playback.current += 1;
    player.current.pause();
    resetSequence();
    setStatus(message);
  }

  function toggle() {
    if (enabled) {
      setEnabled(false);
      stop("Automatic voice alerts off");
      return;
    }
    if (alerting && incident) lastIncident.current = incident;
    setEnabled(true);
    void play(voice);
  }

  function playAll() {
    if (voiceIndex.current !== null) {
      stop("Voice sequence stopped");
      return;
    }
    voiceIndex.current = 0;
    setPlayingAll(true);
    void play(VOICE_ORDER[0]);
  }

  function onClipEnded() {
    if (voiceIndex.current === null) {
      setStatus("Voice clip finished");
      return;
    }
    const next = voiceIndex.current + 1;
    if (next === VOICE_ORDER.length) {
      resetSequence();
      setStatus("Played all three voices");
      return;
    }
    voiceIndex.current = next;
    void play(VOICE_ORDER[next]);
  }

  return (
    <section className="voice" aria-label="Bed 04 voice alert">
      <span className="voice-name">Voice alert</span>
      <select className="btn btn-small" aria-label="Alert voice language" value={voice} disabled={playingAll}
              onChange={(event) => setVoice(event.target.value)}>
        {Object.entries(VOICES).map(([code, label]) => <option key={code} value={code}>{label}</option>)}
      </select>
      <button className="btn btn-small" onClick={() => void play(voice)} disabled={playingAll}>Play voice</button>
      <button className="btn btn-small" onClick={playAll}>{playingAll ? "Stop voice sequence" : "Play All Voices"}</button>
      <button className="btn btn-small" onClick={toggle} disabled={playingAll && !enabled}>
        {enabled ? "Mute alerts" : "Enable voice and play"}
      </button>
      <span className="voice-status" role="status">{status}</span>
      {!status && <span className="voice-status">Demo audio, ElevenLabs</span>}
      <audio ref={player} onEnded={onClipEnded} onError={() => {
        stop("Voice clip unavailable. The check request is still visible on the dashboard.");
      }} />
    </section>
  );
}
