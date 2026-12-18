"use client";

import type { ReactNode } from "react";

export const reflections = [
  { id: "name", title: "What should we call you?", help: "Your first name, or a name you’d love for 2027.", symbol: "☽" },
  { id: "role_or_context", title: "What’s taking up most of your time right now?", help: "A quick snapshot of work, studies, family or daily life.", symbol: "🌍" },
  { id: "roles_2027", title: "Which role would you love to change in 2027?", help: "Think of a role others see you in, like the planner or the peacemaker.", symbol: "🦋" },
  { id: "q_2026_highlight", title: "What’s one 2026 win that still makes you smile?", help: "Even a small moment counts — just whatever comes to mind first.", symbol: "☀" },
  { id: "thankful_before_july", title: "Who’s one person who really had your back in 2026?", help: "A friend, mentor or someone who showed up for you.", symbol: "💛" },
  { id: "ritual_2026", title: "What habit kept you grounded in 2026?", help: "A morning walk, journaling or a few quiet minutes.", symbol: "🪷" },
  { id: "gift_2026", title: "What’s one lesson you’re taking from 2026?", help: "A skill you picked up or a strength you discovered.", symbol: "💎" },
  { id: "q_2027_goal", title: "It’s December 2027. What dream have you made real?", help: "Describe it as if it’s already yours.", symbol: "🌌" },
  { id: "q_2027_blocker", title: "What’s one thing you’re happily leaving behind in 2026?", help: "A fear, an old habit or a limiting belief.", symbol: "🪶" },
  { id: "q_priority", title: "What’s your mantra for 2027?", help: "One word or a short phrase, like “Courage” or “Trust myself.”", symbol: "✦" },
] as const;

export function Progress({ index }: { index: number }) {
  return (
      <div className="reflection-progress">
        <p id="journalProgress" className="journal-progress" aria-live="polite">
          Question {index + 1} of {reflections.length + 1}
        </p>
        <div className="reflection-stars" aria-hidden="true">
          {[{ id: "email" }, ...reflections].map((item, position) => (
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
