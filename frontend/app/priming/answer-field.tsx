"use client";

import type { ChangeEvent } from "react";

export function PrimingAnswer() {
  function changeAnswer(event: ChangeEvent<HTMLTextAreaElement>) {
    event.currentTarget.dispatchEvent(new CustomEvent("manifest:answer-draft"));
  }

  return (
    <div className="typed-note">
      <label htmlFor="typedReply">Your answer</label>
      <textarea id="typedReply" data-owner="react" className="field-textarea" rows={3}
        maxLength={6000} placeholder="Type your answer…" onChange={changeAnswer} />
    </div>
  );
}
