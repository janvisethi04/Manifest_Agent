"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { PrimingEmail } from "./email-form";
import { ReflectionCalendar, reflections } from "./calendar";
import { JourneyStages } from "./journey-stages";
import { journeyTransition } from "./transition";
import { ReflectionNote, useNoteEditor } from "./note-editor";
import { flipPage } from "./page-flip";
import { verifyJourneyEmail, type JourneyState } from "./journey-api";
import { CelestialChandeliers, GlitterField, MysticEyeCrest } from "../voice/sanctuary";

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
  const [step, setStep] = useState<Step>("email");
  const [index, setIndex] = useState(0);
  const [turning, setTurning] = useState(false);
  const [verifyMessage, setVerifyMessage] = useState("");
  const [verifying, setVerifying] = useState(false);
  const modal = useRef<HTMLDialogElement>(null);
  const sheet = useRef<HTMLDivElement>(null);
  const overlays = useRef<HTMLDivElement>(null);
  const move = useRef<AbortController | null>(null);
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
    if (active && !turning && step !== "transition") focusPage(step);
  }, [active, index, step, turning]);

  // A reload resumes from saved prompt keys. Subsequent saves are handled by the active page.
  const loadedIdentity = useRef<string | null>(null);
  useEffect(() => {
    if (!initialized) return;
    const identity = profile?.email ?? null;
    if (!identity) {
      loadedIdentity.current = null;
      setIndex(0);
      setStep("email");
    } else if (loadedIdentity.current !== identity) {
      loadedIdentity.current = identity;
      const open = reflections.findIndex(reflection => !Object.hasOwn(profile!.notes, reflection.id));
      if (open === -1) setStep("roar");
      else { setIndex(open); setStep("calendar"); }
    }
  }, [initialized, profile]);

  useEffect(() => () => {
    move.current?.abort();
    verifyRequest.current?.abort();
    journeyTransition.cancel();
  }, []);

  async function turnTo(nextStep: Step, nextIndex: number, backwards = false, nextProfile?: JourneyState) {
    if (move.current) return;
    const request = new AbortController();
    move.current = request;
    setTurning(true);
    const render = () => {
      if (nextProfile) update(nextProfile);
      setIndex(nextIndex);
      setStep(nextStep);
    };
    try {
      if (sheet.current && overlays.current) await flipPage(sheet.current, overlays.current, render, backwards, request.signal);
      else render();
    } finally {
      if (move.current === request) {
        move.current = null;
        if (!request.signal.aborted) setTurning(false);
      }
    }
  }

  async function next() {
    if (move.current || editor.isLocked || !profile || step !== "calendar") return;
    const answer = editor.answer.trim();
    const shouldSkip = !answer && (!Object.hasOwn(profile.notes, key) || editor.changed);
    if ((shouldSkip || editor.changed) && !await editor.save(shouldSkip ? null : answer)) return;
    if (index < reflections.length - 1) {
      await turnTo("calendar", index + 1);
      return;
    }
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
    <GlitterField />
    <CelestialChandeliers />
    <header id="journalHeading" className="journal-heading" hidden={step === "email" || step === "transition" || step === "roar"}>
      <h2 id="journalTitle">Your 2027 vision</h2>
      <button id="verifyEmailBtn" className="btn-ghost" type="button"
        hidden={!profile?.email_verification_available || profile.email_verified}
        disabled={verifying} onClick={() => void requestVerification()}>Send email verification link</button>
      <p id="emailVerificationStatus" role="status" hidden={!status}>{status}</p>
    </header>
    <div id="journalCalendar" className="journal-calendar" hidden={step === "transition" || step === "roar"}>
      <button id="journalFlip" className="journal-flip" type="submit" aria-label="Flip to the next page"
        form={step === "email" ? "emailForm" : "questionnaireForm"} disabled={turning || editor.isLocked}>Flip me ↷</button>
      <div className="journal-rings" aria-hidden="true" />
      <div className="journal-stack">
        <div id="journalSheet" className="journal-sheet" ref={sheet}>
          <div id="stepEmail" className="journal-cover" hidden={step !== "email"}>
            <div>
              <MysticEyeCrest />
              <h3>Manifest 2027</h3>
              <p className="journal-cover-quote">✦ Your dreams are real · Trust the Universe ✦</p>
              <PrimingEmail ready={initialized && !turning} onStarted={fresh => {
                loadedIdentity.current = fresh.email;
                void turnTo("calendar", 0, false, fresh);
              }} />
            </div>
            <div className="journal-cover-art" aria-hidden="true" />
          </div>
          <div id="stepQuestions" hidden={step !== "calendar"}>
            <ReflectionCalendar index={index} locked={turning || editor.isLocked}
              back={() => { if (index && !editor.isLocked) void turnTo("calendar", index - 1, true); }}
              next={() => void next()}>
              {step === "calendar" && <ReflectionNote editor={editor} prompt={key} />}
            </ReflectionCalendar>
            <p className="journal-whisper">✦ Everything is always working out in my favor ✦</p>
          </div>
        </div>
        <div ref={overlays} style={{ display: "contents" }} aria-hidden="true" />
      </div>
    </div>
    <JourneyStages roarVisible={step === "roar"} roarReady={!editor.isLocked} onContinue={() => void beginHero()}>
      {step === "roar" && <ReflectionNote editor={editor} prompt={key} />}
    </JourneyStages>
  </dialog>;
}
