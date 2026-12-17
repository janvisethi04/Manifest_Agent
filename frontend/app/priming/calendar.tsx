"use client";

import type { ReactNode } from "react";

export const reflections = [
  { id: "name", title: "What should we call you?" },
  { id: "start_2026", title: "How did your 2026 begin?" },
  { id: "role_or_context", title: "What is your current role or life context?" },
  { id: "q_2026_highlight", title: "What’s your biggest 2026 highlight or proud moment?", help: "Or a moment you felt bliss, happiness, or freedom." },
  { id: "thankful_before_july", title: "Who’s one person you’re thankful to?" },
  { id: "ritual_2026", title: "What’s a ritual you actually practise that carried you through 2026?" },
  { id: "gift_2026", title: "What’s the big gift 2026 is handing you?" },
  { id: "q_2027_goal", title: "What’s your top 2027 aspiration?" },
  { id: "q_2027_blocker", title: "What’s your biggest blocker or friction right now?" },
  { id: "q_priority", title: "What’s your main energy or focus priority for 2027?" },
] as const;

export function ReflectionCalendar({ index, locked, back, next, children }: {
  index: number; locked: boolean; back: () => void; next: () => void; children: ReactNode;
}) {
  return (
    <form id="questionnaireForm" onSubmit={event => { event.preventDefault(); next(); }}>
      <div className="reflection-progress">
        <p id="journalProgress" className="journal-progress" aria-live="polite">
          Question {index + 1} of {reflections.length}
        </p>
        <div className="reflection-stars" aria-hidden="true">
          {reflections.map((item, position) => (
            <i key={item.id} className={position === index ? "current" : position < index ? "lit" : ""} />
          ))}
        </div>
      </div>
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
