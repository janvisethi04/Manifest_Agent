"use client";

import type { ReactNode } from "react";

export const reflections = [
  { id: "name", title: "What should we call you?", help: "Your first name or your 2027 alter ego.", symbol: "☽" },
  { id: "role_or_context", title: "What does your life look like right now?", help: "Give us a glimpse of the world you’re navigating today.", symbol: "🌍" },
  { id: "roles_2027", title: "What roles do people see you playing?", help: "Which one are you ready to embrace, upgrade or rewrite in 2027?", symbol: "🦋" },
  { id: "q_2026_highlight", title: "What’s one 2026 win that still makes you smile?", help: "A moment when you felt truly alive, proud or free.", symbol: "☀" },
  { id: "thankful_before_july", title: "Who really had your back in 2026?", help: "Someone whose presence or belief in you made a difference.", symbol: "💛" },
  { id: "ritual_2026", title: "What ritual kept you grounded in 2026?", help: "A habit, practice or quiet moment that kept your inner fire alive.", symbol: "🪷" },
  { id: "gift_2026", title: "What’s the biggest gift 2026 has given you?", help: "A lesson, a discovery or a superpower you’re carrying forward.", symbol: "💎" },
  { id: "q_2027_goal", title: "It’s December 2027. What dream have you made real?", help: "Close your eyes. Describe it as though it’s already yours.", symbol: "🌌" },
  { id: "q_2027_blocker", title: "What are you ready to leave behind in 2026?", help: "A fear, a limiting belief or a pattern you’re ready to release.", symbol: "🪶" },
  { id: "q_priority", title: "What’s your mantra for 2027?", help: "Choose one word or a short phrase to guide your energy.", symbol: "✦" },
] as const;

export function Progress({ index }: { index: number }) {
  return (
      <div className="reflection-progress">
        <p id="journalProgress" className="journal-progress" aria-live="polite">
          Question {index + 1} of {reflections.length + 1}
        </p>
        <div className="reflection-stars" aria-hidden="true">
          {[...reflections, { id: "email" }].map((item, position) => (
            <i key={item.id} className={position === index ? "current" : position < index ? "lit" : ""} />
          ))}
        </div>
      </div>
  );
}

export function ReflectionCalendar({ index, locked, back, next, children }: {
  index: number; locked: boolean; back: () => void; next: () => void; children: ReactNode;
}) {
  return (
    <form id="questionnaireForm" onSubmit={event => { event.preventDefault(); next(); }}>
      {reflections.map((reflection, page) => (
        <div key={reflection.id} data-reflection-page={reflection.id} hidden={page !== index}>
          <h3 className="priming-title">{reflection.title}</h3>
          {"help" in reflection && <p className="modal-sub">{reflection.help}</p>}
        </div>
      ))}
      <div id="primingRecorder">{children}</div>
      <div className="modal-actions">
        <button id="qBackBtn" type="button" className="btn-ghost" hidden={index === 0} disabled={locked}
          onClick={back}>← Back</button>
        <button id="startCallFromModalBtn" type="submit" className="btn-call" disabled={locked}>
          {index < reflections.length - 1 ? "Next →" : "Continue →"}
        </button>
      </div>
    </form>
  );
}
