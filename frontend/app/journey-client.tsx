"use client";

import Script from "next/script";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { PrimingEmail } from "./priming/email-form";
import { PrimingAnswer } from "./priming/answer-field";

export function JourneyClient({ markup }: { markup: string }) {
  const [slots, setSlots] = useState<{ email: HTMLElement; answer: HTMLElement } | null>(null);

  useEffect(() => {
    const email = document.getElementById("reactPrimingEmailSlot");
    const answer = document.getElementById("reactPrimingAnswerSlot");
    if (email && answer) setSlots({ email, answer });
  }, []);

  return (
    <>
      <div style={{ display: "contents" }} dangerouslySetInnerHTML={{ __html: markup }} />
      {slots && createPortal(<PrimingEmail />, slots.email)}
      {slots && createPortal(<PrimingAnswer />, slots.answer)}
      {slots && <Script src="/journey-runtime.js" strategy="afterInteractive" />}
    </>
  );
}
