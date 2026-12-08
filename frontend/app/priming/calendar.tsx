"use client";

import type { ReactNode } from "react";

export const reflections = [
  { id: "name", title: "What should we call you?" },
  { id: "start_2026", title: "How did your 2026 begin?" },
  { id: "pride_before_july", title: "What’s one moment you’re proud of?", period: "Before July", help: "Or a moment you felt bliss, happiness, or freedom." },
  { id: "thankful_before_july", title: "Who’s one person you’re thankful to?", period: "Before July" },
  { id: "pride_after_july", title: "What’s one moment you’re proud of?", period: "After July", help: "Or a moment you felt bliss, happiness, or freedom." },
  { id: "thankful_after_july", title: "Who’s one person you’re thankful to?", period: "After July" },
  { id: "july_2026", title: "July itself. What happened?", help: "A whole month is a lot to remember. One little thing is enough." },
  { id: "ritual_2026", title: "What’s a ritual you actually practise that carried you through 2026?" },
  { id: "gift_2026", title: "What’s the big gift 2026 is handing you?" },
  { id: "meaning_2027", title: "What’s your 2027 dream? Say it out loud." },
] as const;

export function ReflectionCalendar({ index, locked, back, next, children }: {
  index: number; locked: boolean; back: () => void; next: () => void; children: ReactNode;
}) {
  return (
    <form id="questionnaireForm" onSubmit={event => { event.preventDefault(); next(); }}>
      <p id="journalProgress" className="journal-progress" aria-live="polite">
        {index > 0 ? `Reflection ${index} of ${reflections.length - 1}` : "Before you reflect"}
      </p>
      {reflections.map((reflection, page) => (
        <div key={reflection.id} data-reflection-page={reflection.id} hidden={page !== index}>
          {"period" in reflection && <p className="reflection-period">{reflection.period}</p>}
          <h3 className="priming-title">{reflection.title}</h3>
          {"help" in reflection && <p className="modal-sub">{reflection.help}</p>}
        </div>
      ))}
      <div id="primingRecorder">{children}</div>
      <div className="modal-actions">
        <button id="qBackBtn" type="button" className="btn-ghost" disabled={locked || index === 0}
          onClick={back}>← Back</button>
        <button id="startCallFromModalBtn" type="submit" className="btn-call" disabled={locked}>
          {index < reflections.length - 1 ? "Next page ↷" : "Continue →"}
        </button>
      </div>
    </form>
  );
}
