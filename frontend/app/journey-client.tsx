"use client";

import { useEffect, useRef, useState } from "react";
import { PrimingDialog } from "./priming/dialog";
import { readJourney, verifyJourneyEmail, type JourneyState } from "./priming/journey-api";
import { HeroCall, type Turn } from "./voice/call";
import { Conversation, nearTranscriptEnd } from "./voice/conversation";
import { HeroStatus, HeroVoiceButtons, heroControls, useHeroView } from "./voice/controls";
import { HeroOrb } from "./voice/orb";
import { voiceSession } from "./voice/session";

const visitKey = "hero_voice_journey_state";
const affirmations = [
  "The Universe is always working in my favor.",
  "Dear Universe, show me how good it gets.",
  "What I seek is already seeking me in divine timing.",
  "I am a magnet for aligned opportunities and abundance.",
  "I step into the center of my own light and trust the unfolding.",
];
type Visit = { email: string; userName: string; callCompleted: boolean; completedCallId: string | null; transcript: Turn[] };

function readVisit(email: string): Visit | null {
  try {
    const saved = JSON.parse(sessionStorage.getItem(visitKey) ?? "null") as Partial<Visit> | null;
    if (saved?.email !== email) return null;
    const transcript = Array.isArray(saved.transcript) ? saved.transcript.filter(
      entry => entry && (entry.role === "user" || entry.role === "hero") && typeof entry.text === "string",
    ) : [];
    return { email, userName: saved.userName ?? "", callCompleted: saved.callCompleted === true,
      completedCallId: typeof saved.completedCallId === "string" ? saved.completedCallId : null, transcript };
  } catch { return null; }
}

function saveVisit(visit: Visit) {
  try { sessionStorage.setItem(visitKey, JSON.stringify(visit)); } catch { /* The server retains the authoritative profile. */ }
}

function VoiceIcons() {
  return <svg xmlns="http://www.w3.org/2000/svg" width="0" height="0" aria-hidden="true" style={{ position: "absolute" }}>
    <symbol id="icon-mic" viewBox="0 0 24 24">
      <g fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round">
        <rect x="9" y="3" width="6" height="12" rx="3" />
        <path d="M5 11v1a7 7 0 0 0 14 0v-1m-7 8v3m-3 0h6" />
      </g>
    </symbol>
    <symbol id="icon-voice" viewBox="0 0 24 24">
      <path d="M4 9v6h4l5 4V5L8 9H4zm12 0a4 4 0 0 1 0 6m2-9a8 8 0 0 1 0 12" fill="none"
        stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </symbol>
    <symbol id="icon-end" viewBox="0 0 24 24"><rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" /></symbol>
  </svg>;
}

export function JourneyClient() {
  const [initialized, setInitialized] = useState(false);
  const [profile, setProfile] = useState<JourneyState | null>(null);
  const [entered, setEntered] = useState(false);
  const [verificationError, setVerificationError] = useState(false);
  const [board, setBoard] = useState<{ id: string | null; direct: boolean } | null>(null);
  const [affirmationIndex, setAffirmationIndex] = useState(0);
  const activeProfile = useRef<JourneyState | null>(null);
  const inHero = useRef(false);
  const { completed } = useHeroView();

  const [call] = useState(() => new HeroCall({
    getVoice: () => document.querySelector<HTMLSelectElement>("#voiceSelect")?.value ?? "Aoede",
    follow: () => {
      const log = document.getElementById("messages");
      return !log || nearTranscriptEnd(log);
    },
    measure: () => new URLSearchParams(location.search).get("voiceMetrics") === "1",
    completed: (id, transcript) => {
      const author = activeProfile.current;
      if (!author) return;
      saveVisit({ email: author.email, userName: author.name, callCompleted: true, completedCallId: id, transcript });
      setBoard({ id, direct: false });
    },
  }));

  function update(fresh: JourneyState | null) {
    activeProfile.current = fresh;
    setProfile(fresh);
  }

  function enter() {
    inHero.current = true;
    setEntered(true);
  }

  useEffect(() => {
    // The browser probes exercise acquisition and cancellation directly on the page-scoped service.
    window.manifestVoiceSession = voiceSession;
    heroControls.bind({
      call: () => {
        if (inHero.current) call.toggle("voice");
      },
      mute: () => { if (inHero.current) call.mute(); },
      send: (text) => { if (inHero.current) call.submit(text); },
    });
    const request = new AbortController();
    const signal = request.signal;
    async function initialize() {
      const token = new URLSearchParams(location.hash.slice(1)).get("verify");
      if (token) {
        try {
          const verified = await verifyJourneyEmail(token, signal);
          if (signal.aborted) return;
          history.replaceState(null, "", location.pathname + location.search);
          setVerificationError(!verified);
        } catch {
          if (!signal.aborted) setVerificationError(true);
        }
      }
      try {
        const fresh = await readJourney(signal);
        if (signal.aborted) return;
        update(fresh);
        if (!fresh?.notes.roar_2027) return;
        const saved = readVisit(fresh.email);
        const directId = new URLSearchParams(location.search).get("board");
        const direct = directId && /^[a-f\d-]{36}$/i.test(directId);
        if (!saved && !direct) return;
        enter();
        if (saved) {
          call.restore(saved.transcript, saved.callCompleted);
          // Drop stale legacy board payloads from storage without displaying them.
          saveVisit(saved);
        }
        if (direct && directId) setBoard({ id: directId, direct: true });
        else if (saved?.callCompleted) setBoard({ id: saved.completedCallId, direct: false });
      } catch {
        // The email entry stays available when the session lookup is offline.
      } finally {
        if (!signal.aborted) setInitialized(true);
      }
    }
    const hide = () => call.stop(false);
    window.addEventListener("pagehide", hide);
    void initialize();
    return () => {
      request.abort();
      window.removeEventListener("pagehide", hide);
      if (call.active) hide();
    };
  }, [call]);

  return <>
    <VoiceIcons />
    <main id="heroExperience" className="container" hidden={!entered} inert={!entered}>
      <section className="card voice-panel" aria-labelledby="voiceTitle">
        <header className="voice-intro">
          <div className="celestial-crest" aria-hidden="true">
            <span className="celestial-line" />
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.4">
              <path d="M12 2v4M12 18v4M2 12h4M18 12h4M5.6 5.6l2.8 2.8M15.6 15.6l2.8 2.8M18.4 5.6l-2.8 2.8M8.4 15.6l-2.8 2.8" strokeLinecap="round" />
              <circle cx="12" cy="12" r="2.2" fill="currentColor" />
            </svg>
            <span className="celestial-line" />
          </div>
          <h1 id="voiceTitle"><span className="brand-orb" aria-hidden="true" />Speak It Into Being</h1>
          <p>A dreamy voice ritual for setting cosmic intentions</p>
          <button type="button" className="affirmation-ribbon" title="Tap for another manifestation affirmation"
            onClick={() => setAffirmationIndex(i => (i + 1) % affirmations.length)}>
            <span className="affirmation-star" aria-hidden="true">✦</span>
            <span>{affirmations[affirmationIndex]}</span>
            <span className="affirmation-star" aria-hidden="true">✦</span>
          </button>
        </header>
        <HeroStatus />
        <HeroOrb />
        <div id="memoryBadge" className="memory-badge">Hero remembers your last conversation</div>
        <div className="dock">
          <HeroVoiceButtons />
          <a className="conversation-jump" href="#conversation">Conversation ↓</a>
          <button id="editOnboardingBtn" type="button" className="btn-ghost" hidden={!completed}
            onClick={() => {
              call.reset();
              inHero.current = false;
              setEntered(false);
              setBoard(null);
              update(null);
              try { sessionStorage.removeItem(visitKey); } catch { /* Storage may be unavailable. */ }
            }}>Start new session</button>
        </div>
      </section>
      <Conversation board={board} />
    </main>
    <PrimingDialog active={!entered} initialized={initialized} profile={profile} verificationError={verificationError}
      update={update} complete={(fresh, context) => {
        update(fresh);
        enter();
        saveVisit({ email: fresh.email, userName: fresh.name, callCompleted: false, completedCallId: null, transcript: [] });
        void call.start(fresh.typed_answers?.roar_2027 ? "listen" : "voice", context);
      }} />
  </>;
}
