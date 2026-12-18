"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { PrimingEmail } from "./email-form";
import { Progress, ReflectionCalendar, reflections } from "./calendar";
import { JourneyStages } from "./journey-stages";
import { journeyTransition } from "./transition";
import { ReflectionNote, useNoteEditor } from "./note-editor";
import { verifyJourneyEmail, type JourneyState } from "./journey-api";

type Step = "email" | "calendar" | "transition" | "roar";
type Props = {
  active: boolean;
  initialized: boolean;
  profile: JourneyState | null;
  verificationError: boolean;
  update: (profile: JourneyState) => void;
  complete: (profile: JourneyState, context?: AudioContext) => void;
};

export function PrimingDialog({ active, initialized, profile, verificationError, update, complete }: Props) {
  const [step, setStep] = useState<Step>("calendar");
  const [index, setIndex] = useState(0);
  const [verifyMessage, setVerifyMessage] = useState("");
  const [verifying, setVerifying] = useState(false);
  const modal = useRef<HTMLDialogElement>(null);
  const verifyRequest = useRef<AbortController | null>(null);
  const key = step === "roar" ? "roar_2027" : reflections[index].id;
  const editor = useNoteEditor(key, profile, update);

  function focusPage(next: Step) {
    const dialog = modal.current;
    if (!dialog?.open) return;
    dialog.scrollTop = 0;
    dialog.querySelector<HTMLElement>(next === "email" ? "#emailInput" : "#recordNoteBtn")?.focus();
  }

  useLayoutEffect(() => {
    const element = modal.current;
    if (!element) return;
    if (active && !element.open) element.showModal();
    else if (!active && element.open) element.close();
  }, [active]);

  useLayoutEffect(() => {
    if (active && step !== "transition") focusPage(step);
  }, [active, index, step]);

  // A reload resumes from saved prompt keys. Subsequent saves are handled by the active page.
  const loadedIdentity = useRef<string | null>(null);
  useEffect(() => {
    if (!initialized) return;
    const identity = profile?.email ?? null;
    if (identity === null) {
      loadedIdentity.current = null;
      setIndex(0);
      setStep("calendar");
    } else if (loadedIdentity.current !== identity) {
      loadedIdentity.current = identity;
      const open = reflections.findIndex(reflection => !Object.hasOwn(profile!.notes, reflection.id));
      if (open === -1) setStep(identity ? "roar" : "email");
      else { setIndex(open); setStep("calendar"); }
    }
  }, [initialized, profile]);

  useEffect(() => () => {
    verifyRequest.current?.abort();
    journeyTransition.cancel();
  }, []);

  async function next() {
    if (editor.isLocked || !profile || step !== "calendar") return;
    const answer = editor.answer.trim();
    const shouldSkip = !answer && (!Object.hasOwn(profile.notes, key) || editor.changed);
    if ((shouldSkip || editor.changed) && !await editor.save(shouldSkip ? null : answer)) return;
    if (index < reflections.length - 1) {
      setIndex(index + 1);
      return;
    }
    if (!profile.email) return setStep("email");
    await transition();
  }

  async function transition() {
    setStep("transition");
    if (modal.current) modal.current.scrollTop = 0;
    if (await journeyTransition.run(matchMedia("(prefers-reduced-motion: reduce)").matches)) setStep("roar");
  }

  async function beginHero() {
    if (!profile || editor.isLocked) return;
    const roarAnswer = editor.answer.trim();
    const shouldSkip = !roarAnswer && (!Object.hasOwn(profile.notes, "roar_2027") || editor.changed);
    let context: AudioContext | undefined;
    if (editor.changed) {
      const Audio = window.AudioContext ?? (window as Window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      try {
        if (Audio) {
          context = new Audio({ sampleRate: 24000 });
          void context.resume().catch(() => {});
        }
      } catch { /* The typed journey can continue without output audio. */ }
    }
    const fresh = (shouldSkip || editor.changed) ? await editor.save(shouldSkip ? null : roarAnswer) : profile;
    if (fresh && Object.hasOwn(fresh.notes, "roar_2027") && modal.current?.open) {
      editor.reset();
      complete(fresh, context);
    } else if (context) void context.close().catch(() => {});
  }

  async function requestVerification() {
    if (verifyRequest.current) return;
    const request = new AbortController();
    verifyRequest.current = request;
    setVerifying(true);
    try {
      const sent = await verifyJourneyEmail(null, request.signal);
      setVerifyMessage(sent ? "Check your inbox for the link and open it in this browser."
        : "Could not request a verification link. Try again.");
    } catch {
      if (!request.signal.aborted) setVerifyMessage("Could not request a verification link. Try again.");
    } finally {
      if (verifyRequest.current === request) verifyRequest.current = null;
      if (!request.signal.aborted) setVerifying(false);
    }
  }

  const status = verifyMessage || (profile?.email_verified ? "Email verified"
    : verificationError ? "This link could not be verified. Request a new one." : "");
  return <dialog id="onboardingModal" ref={modal} aria-labelledby="journalTitle"
    className={step === "email" ? "modal-card" : "modal-card priming-stage"}
    onCancel={event => event.preventDefault()}>
    <div className="lotus-sky" aria-hidden="true">
      <span>{step === "calendar" ? reflections[index].symbol : step === "email" ? "💌" : "✦"}</span>
      <div className="lotus-orbit"></div>
      <span>∞</span>
    </div>
    <header id="journalHeading" className="journal-heading" hidden={step === "email" || step === "transition" || step === "roar"}>
      <h2 id="journalTitle">Your 2027 vision</h2>
      <button id="verifyEmailBtn" className="btn-ghost" type="button"
        hidden={!profile?.email_verification_available || profile.email_verified}
        disabled={verifying} onClick={() => void requestVerification()}>Send email verification link</button>
      <p id="emailVerificationStatus" role="status" hidden={!status}>{status}</p>
    </header>
    {initialized && !profile && <p role="alert">Couldn’t open your reflection. Please reload to retry.</p>}
    <div id="journalCalendar" className="journal-calendar" hidden={!profile || step === "transition" || step === "roar"}>
      <div className="journal-stack">
        <div id="journalSheet" className="journal-sheet">
          <Progress index={step === "email" ? reflections.length : index} />
          <div id="stepEmail" className="journal-cover" hidden={step !== "email"}>
            <div>
              <h3>Where should we send your personal Manifest 2027 Board?</h3>
              <p className="journal-cover-quote">Enter your email to receive your vision for 2027.</p>
              <PrimingEmail back={() => { setIndex(reflections.length - 1); setStep("calendar"); }} ready={initialized} onStarted={fresh => {
                loadedIdentity.current = fresh.email;
                update(fresh);
                void transition();
              }} />
            </div>
          </div>
          <div id="stepQuestions" hidden={step !== "calendar"}>
            <ReflectionCalendar index={index} locked={editor.isLocked}
              back={() => { if (index && !editor.isLocked) setIndex(index - 1); }}
              next={() => void next()}>
              {step === "calendar" && <ReflectionNote editor={editor} prompt={key} />}
            </ReflectionCalendar>
          </div>
        </div>
      </div>
    </div>
    <JourneyStages roarVisible={step === "roar"} roarReady={!editor.isLocked} onContinue={() => void beginHero()}>
      {step === "roar" && <ReflectionNote editor={editor} prompt={key} />}
    </JourneyStages>
  </dialog>;
}
