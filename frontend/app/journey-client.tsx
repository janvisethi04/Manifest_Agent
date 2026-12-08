"use client";

import Script from "next/script";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { PrimingEmail } from "./priming/email-form";
import { PrimingAnswer } from "./priming/answer-field";
import { voiceSession } from "./voice/session";
import { VoiceTranscript } from "./voice/transcript";

export function JourneyClient({ markup }: { markup: string }) {
  const [slots, setSlots] = useState<{ email: HTMLElement; answer: HTMLElement; transcript: HTMLElement } | null>(null);

  useEffect(() => {
    const email = document.getElementById("reactPrimingEmailSlot");
    const answer = document.getElementById("reactPrimingAnswerSlot");
    const transcript = document.getElementById("reactVoiceTranscriptSlot");
    if (email && answer && transcript) {
      window.manifestVoiceSession = voiceSession;
      setSlots({ email, answer, transcript });
    }
  }, []);

  return (
    <>
      <div style={{ display: "contents" }} dangerouslySetInnerHTML={{ __html: markup }} />
      {slots && createPortal(<PrimingEmail />, slots.email)}
      {slots && createPortal(<PrimingAnswer />, slots.answer)}
      {slots && createPortal(<VoiceTranscript />, slots.transcript)}
      {slots && <Script src="/journey-runtime.js" strategy="afterInteractive" />}
    </>
  );
}
