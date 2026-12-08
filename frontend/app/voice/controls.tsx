"use client";

import { useSyncExternalStore } from "react";

const initial = {
  status: "Ready to set an intention", live: false,
  callText: "Start voice session", callDisabled: false, canEnd: false,
  muteText: "Mute", muteDisabled: true, voiceDisabled: false,
  draftDisabled: true, sendDisabled: true,
  quickPrompts: false, completed: false,
};
type View = typeof initial;
type Actions = { call: () => void; mute: () => void; send: (text: string) => void };

class HeroControls {
  private view: View = initial;
  private listeners = new Set<() => void>();
  private actions: Actions | null = null;

  getSnapshot = () => this.view;
  getServerSnapshot = () => initial;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  update(changes: Partial<View>) {
    const keys = Object.keys(changes) as Array<keyof View>;
    if (keys.every(key => changes[key] === this.view[key])) return;
    this.view = { ...this.view, ...changes };
    this.listeners.forEach(listener => listener());
  }

  reset() { this.update(initial); }

  bind(actions: Actions) { this.actions = actions; }
  call = () => this.actions?.call();
  mute = () => this.actions?.mute();
  send = (text: string) => this.actions?.send(text);
}

declare global {
  interface Window {
    manifestHeroControls?: HeroControls;
  }
}

export const heroControls = new HeroControls();

export function useHeroView() {
  return useSyncExternalStore(heroControls.subscribe, heroControls.getSnapshot, heroControls.getServerSnapshot);
}

export function HeroStatus() {
  const { live, status } = useHeroView();
  return (
    <div id="statusPill" className={live ? "status-pill live" : "status-pill"} role="status">
      <span className="status-dot" aria-hidden="true" />
      <span id="statusText">{status}</span>
    </div>
  );
}

export function HeroVoiceButtons() {
  const view = useHeroView();
  return (
    <>
      <div className="dock-box">
        <button id="muteBtn" type="button" className="btn-mute" disabled={view.muteDisabled} onClick={heroControls.mute}>
          <svg aria-hidden="true"><use href="#icon-mic" /></svg><span>{view.muteText}</span>
        </button>
        <button id="callBtn" type="button" className={view.canEnd ? "btn-end" : "btn-call"} disabled={view.callDisabled}
          onClick={heroControls.call}>
          <svg className="mic-icon" aria-hidden="true"><use href="#icon-mic" /></svg>
          <svg className="end-icon" aria-hidden="true"><use href="#icon-end" /></svg>
          <span>{view.callText}</span>
        </button>
      </div>
      <div className="dock-box">
        <label className="dock-label" htmlFor="voiceSelect">
          <svg aria-hidden="true"><use href="#icon-voice" /></svg>Agent voice
        </label>
        <select id="voiceSelect" disabled={view.voiceDisabled}>
          <option value="Aoede">Aoede · Warm</option>
          <option value="Puck">Puck · Friendly</option>
          <option value="Kore">Kore · Gentle</option>
          <option value="Charon">Charon · Grounded</option>
        </select>
      </div>
    </>
  );
}

export function HeroChatForm() {
  const { draftDisabled, sendDisabled } = useHeroView();
  return (
    <form id="textForm" className="text-form" onSubmit={event => {
      event.preventDefault();
      const input = event.currentTarget.elements.namedItem("message");
      if (!(input instanceof HTMLInputElement) || !input.value.trim() || sendDisabled) return;
      heroControls.send(input.value.trim());
      input.value = "";
    }}>
      <input id="textInput" name="message" type="text" aria-label="Message" placeholder="Type a message…" autoComplete="off"
        disabled={draftDisabled} />
      <button id="sendBtn" type="submit" className="btn-send" aria-label="Send" disabled={sendDisabled}>→</button>
    </form>
  );
}
