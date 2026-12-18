"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";
import { startJourney, type JourneyState } from "./journey-api";

export function PrimingEmail({ ready, onStarted, back }: { back: () => void; ready: boolean; onStarted: (state: JourneyState) => void }) {
  const formRef = useRef<HTMLFormElement>(null);
  const request = useRef<AbortController | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => () => request.current?.abort(), []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    if (!ready || request.current || form.closest("[inert]")) return;

    const email = new FormData(form).get("email");
    if (typeof email !== "string") return;
    const controller = new AbortController();
    request.current = controller;
    setPending(true);
    setError("");
    try {
      const data = await startJourney(email, controller.signal);
      if (formRef.current === form && !controller.signal.aborted) {
        onStarted(data);
      }
    } catch (failure) {
      if (!controller.signal.aborted) {
        setError(failure instanceof Error ? failure.message : "Could not open your reflection. Try again.");
      }
    } finally {
      if (request.current === controller) {
        request.current = null;
        if (!controller.signal.aborted) setPending(false);
      }
    }
  }

  return (
    <form id="emailForm" data-owner="react" ref={formRef} onSubmit={submit}>
      <div className="field-group">
        <label htmlFor="emailInput">What’s your email address?</label>
        <input id="emailInput" name="email" className="field-input" type="email"
          placeholder="you@example.com" autoComplete="email" required />
      </div>
      <div id="emailError" className="modal-error" role="alert"
        style={{ display: error ? "block" : "none" }}>{error}</div>
      <button id="emailNextBtn" type="submit" className="btn-call" disabled={!ready || pending}>Create My Manifest 2027 Board ✨</button>
      <button id="emailBack" type="button" className="btn-ghost" disabled={pending} onClick={back}>← Back</button>
    </form>
  );
}
