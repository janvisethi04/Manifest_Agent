"use client";

import Script from "next/script";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { PrimingEmail } from "./priming/email-form";
import { PrimingAnswer } from "./priming/answer-field";
import { ReflectionCalendar } from "./priming/calendar";
import { JourneyStages } from "./priming/journey-stages";
import { journeyTransition } from "./priming/transition";
import { primingControls } from "./priming/controls";
import { voiceSession } from "./voice/session";
import { VoiceTranscript } from "./voice/transcript";
import { HeroChatForm, HeroStatus, HeroVoiceButtons, heroControls } from "./voice/controls";
import { boardPreview } from "./board/preview";
import { HeroOrb, orbMotion } from "./voice/orb";
import { HeroCall } from "./voice/call";
import { boardPresentation } from "./board/card";

export function JourneyClient({ markup }: { markup: string }) {
  const [slots, setSlots] = useState<{
    email: HTMLElement; answer: HTMLElement; calendar: HTMLElement; stages: HTMLElement; transcript: HTMLElement;
    heroStatus: HTMLElement; heroOrb: HTMLElement; voiceButtons: HTMLElement; chatForm: HTMLElement;
  } | null>(null);

  useEffect(() => {
    const email = document.getElementById("reactPrimingEmailSlot");
    const answer = document.getElementById("reactPrimingAnswerSlot");
    const calendar = document.getElementById("reactCalendarSlot");
    const stages = document.getElementById("reactStagesSlot");
    const transcript = document.getElementById("reactVoiceTranscriptSlot");
    const heroStatus = document.getElementById("reactHeroStatusSlot");
    const heroOrb = document.getElementById("reactHeroOrbSlot");
    const voiceButtons = document.getElementById("reactVoiceButtonsSlot");
    const chatForm = document.getElementById("reactChatFormSlot");
    if (email && answer && calendar && stages && transcript && heroStatus && heroOrb && voiceButtons && chatForm) {
      window.manifestVoiceSession = voiceSession;
      window.manifestPrimingTransition = journeyTransition;
      window.manifestPrimingControls = primingControls;
      window.manifestHeroControls = heroControls;
      window.manifestBoardPreview = boardPreview;
      window.manifestOrbMotion = orbMotion;
      window.ManifestHeroCall = HeroCall;
      window.manifestBoardPresentation = boardPresentation;
      setSlots({ email, answer, calendar, stages, transcript, heroStatus, heroOrb, voiceButtons, chatForm });
    }
  }, []);

  return (
    <>
      <div style={{ display: "contents" }} dangerouslySetInnerHTML={{ __html: markup }} />
      {slots && createPortal(<PrimingEmail />, slots.email)}
      {slots && createPortal(<PrimingAnswer />, slots.answer)}
      {slots && createPortal(<ReflectionCalendar />, slots.calendar)}
      {slots && createPortal(<JourneyStages />, slots.stages)}
      {slots && createPortal(<VoiceTranscript />, slots.transcript)}
      {slots && createPortal(<HeroStatus />, slots.heroStatus)}
      {slots && createPortal(<HeroOrb />, slots.heroOrb)}
      {slots && createPortal(<HeroVoiceButtons />, slots.voiceButtons)}
      {slots && createPortal(<HeroChatForm />, slots.chatForm)}
      {slots && <Script src="/journey-runtime.js" strategy="afterInteractive" />}
    </>
  );
}
