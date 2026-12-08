"use client";

import Script from "next/script";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { PrimingEmail } from "./priming/email-form";

export function JourneyClient({ markup }: { markup: string }) {
  const [emailSlot, setEmailSlot] = useState<HTMLElement | null>(null);

  useEffect(() => {
    setEmailSlot(document.getElementById("reactPrimingEmailSlot"));
  }, []);

  return (
    <>
      <div style={{ display: "contents" }} dangerouslySetInnerHTML={{ __html: markup }} />
      {emailSlot && createPortal(<PrimingEmail />, emailSlot)}
      {emailSlot && <Script src="/journey-runtime.js" strategy="afterInteractive" />}
    </>
  );
}
