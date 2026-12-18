"use client";

import type { ReactNode } from "react";

export const reflections = [
  { id: "name", title: "First name—or your 2027 alter ego?", help: "Imagine your future self calling your name. What do you hear?", symbol: "☽" },
  { id: "role_or_context", title: "Give us the quick snapshot of your life right now—what’s your main world today?", help: "What part of your current reality are you ready to outgrow?", symbol: "🌍" },
  { id: "roles_2027", title: "What hats do people usually see you wearing—and which one are you ready to upgrade in 2027?", help: "Think of the roles you play at home, at work or with friends.", symbol: "🦋" },
  { id: "q_2026_highlight", title: "What’s one 2026 win that still makes you smile?", help: "A moment when you felt truly alive, proud or free.", symbol: "☀" },
  { id: "thankful_before_july", title: "Who’s one person who really had your back in 2026?", help: "Someone whose presence or belief in you made a difference.", symbol: "💛" },
  { id: "ritual_2026", title: "What’s one daily habit or ritual that kept you grounded through 2026?", help: "A habit, practice or quiet moment that kept your inner fire alive.", symbol: "🪷" },
  { id: "gift_2026", title: "What’s the biggest lesson or superpower you’re taking with you from 2026?", help: "What did 2026 teach you about yourself?", symbol: "💎" },
  { id: "q_2027_goal", title: "Fast-forward to the end of 2027: what’s one big dream you’ve already made real?", help: "Close your eyes. Describe it as though it’s already yours.", symbol: "🌌" },
  { id: "q_2027_blocker", title: "What’s one thing you’re happily leaving behind in 2026?", help: "A fear, a limiting belief or a pattern you’re ready to release.", symbol: "🪶" },
  { id: "q_priority", title: "Pick one word or short mantra for your 2027 energy.", help: "What will be your North Star this year?", symbol: "✦" },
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
