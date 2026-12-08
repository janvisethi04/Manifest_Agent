"use client";

import { useLayoutEffect, useSyncExternalStore } from "react";
import { voiceSession } from "./session";

export function VoiceTranscript() {
  const store = voiceSession.transcript;
  const messages = useSyncExternalStore(store.subscribe, store.getSnapshot, store.getServerSnapshot);
  useLayoutEffect(() => {
    const container = document.getElementById("messages");
    const latest = document.getElementById("chatLatest");
    if (!container || !latest) return;
    const empty = document.getElementById("emptyState");
    if (empty) empty.style.display = messages.length ? "none" : "";
    if (store.follow) container.scrollTop = container.scrollHeight;
    latest.hidden = container.scrollHeight - container.clientHeight - container.scrollTop <= 32;
  }, [messages, store]);

  return messages.map(message => <div className={`msg ${message.role}`} key={message.id}>{message.text}</div>);
}
