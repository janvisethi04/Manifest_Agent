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

export function JourneyClient({ markup }: { markup: string }) {
  const [slots, setSlots] = useState<{
    email: HTMLElement; answer: HTMLElement; calendar: HTMLElement; stages: HTMLElement; transcript: HTMLElement;
  } | null>(null);

  useEffect(() => {
    const email = document.getElementById("reactPrimingEmailSlot");
    const answer = document.getElementById("reactPrimingAnswerSlot");
    const calendar = document.getElementById("reactCalendarSlot");
    const stages = document.getElementById("reactStagesSlot");
    const transcript = document.getElementById("reactVoiceTranscriptSlot");
    if (email && answer && calendar && stages && transcript) {
      window.manifestVoiceSession = voiceSession;
      window.manifestPrimingTransition = journeyTransition;
      window.manifestPrimingControls = primingControls;
      setSlots({ email, answer, calendar, stages, transcript });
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
      {slots && <Script src="/journey-runtime.js" strategy="afterInteractive" />}
    </>
  );
}
