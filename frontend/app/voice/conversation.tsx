"use client";

import { useCallback, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import { BoardOutcome } from "../board/outcome";
import { heroControls, HeroChatForm, useHeroView } from "./controls";
import { CelestialChandeliers, GlitterField } from "./sanctuary";
import { voiceSession } from "./session";

const prompts = ["I have zero clarity about 2027", "Stuck after 2026", "Need a fresh start"];

export const nearTranscriptEnd = (element: HTMLElement) =>
  element.scrollHeight - element.clientHeight - element.scrollTop <= 32;

export function Conversation({ board }: { board: { id: string | null; direct: boolean } | null }) {
  const store = voiceSession.transcript;
  const messages = useSyncExternalStore(store.subscribe, store.getSnapshot, store.getServerSnapshot);
  const { quickPrompts, sendDisabled } = useHeroView();
  const log = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const [latest, setLatest] = useState(false);

  const updateScroll = useCallback(() => {
    const element = log.current;
    if (!element) return;
    if (follow.current) element.scrollTop = element.scrollHeight;
    setLatest(!nearTranscriptEnd(element));
  }, []);

  useLayoutEffect(() => {
    follow.current = store.follow;
    updateScroll();
  }, [messages, store, updateScroll]);

  return <section id="conversation" className="card chat-panel" aria-labelledby="chatTitle">
    <GlitterField />
    <CelestialChandeliers />
    <header className="chat-header">
      <h2 id="chatTitle"><span className="chat-header-symbol" aria-hidden="true">✦</span>Conversation</h2>
      <span className="chat-badge-done" aria-hidden="true">And so it is done</span>
      <button id="chatLatest" className="chat-latest" type="button" aria-controls="messages" hidden={!latest}
        onClick={() => { follow.current = true; log.current?.focus({ preventScroll: true }); updateScroll(); }}>Latest ↓</button>
    </header>
    <div id="messages" className="messages" role="log" aria-label="Transcript" tabIndex={0} ref={log}
      onScroll={event => {
        follow.current = nearTranscriptEnd(event.currentTarget);
        setLatest(!follow.current);
      }}>
      <div id="emptyState" className="empty-state" hidden={messages.length > 0 || Boolean(board)}>
        <div className="empty-parchment">
          <div className="empty-celestial" aria-hidden="true">☽ ✦ ☼</div>
          <p className="empty-quote">“I deserve it. I attract it. I receive it. I am it.”</p>
          <p>Dear Universe, show me how good it gets. Your manifestation transcript will appear here.</p>
          <div className="empty-pillars" aria-hidden="true">
            <span>∞ Infinity</span>
            <span>♡ Love</span>
            <span>☼ Success</span>
          </div>
        </div>
      </div>
      {messages.map(message => <div className={`msg ${message.role}`} key={message.id}>{message.text}</div>)}
      {board && <BoardOutcome key={`${board.id}:${board.direct}`} id={board.id} direct={board.direct} onRender={updateScroll} />}
    </div>
    <div id="quickPrompts" className="quick-prompts" hidden={!quickPrompts} style={{ display: "flex" }}>
      {prompts.map(prompt => <button key={prompt} type="button" className="quick-chip" disabled={sendDisabled}
        onClick={() => heroControls.send(prompt)}>{prompt}</button>)}
    </div>
    <HeroChatForm />
  </section>;
}
