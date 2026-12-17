"use client";

import { useEffect, useRef, useState } from "react";
import { voiceSession } from "../voice/session";
import { saveReflection, type JourneyState } from "./journey-api";

type Draft = { blob: Blob; url: string; saved: boolean };
type Recording = Awaited<ReturnType<typeof voiceSession.recordNote>>;
type Operation = AbortController;

export function useNoteEditor(key: string, profile: JourneyState | null, apply: (profile: JourneyState) => void) {
  const written = useRef(new Map<string, string>());
  const drafts = useRef(new Map<string, Draft>());
  const operation = useRef<Operation | null>(null);
  const capture = useRef<Recording | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const [recording, setRecording] = useState(false);
  const [notice, setNotice] = useState<{ text: string; error?: boolean; key: string } | null>(null);
  const [, redraw] = useState(0);
  const savedText = profile?.typed_answers?.[key] ?? "";
  const answer = written.current.get(key) ?? savedText;
  const changed = answer.trim() !== savedText;
  const draft = drafts.current.get(key);
  const hasResponse = Boolean(profile?.notes[key]);
  const isLocked = busy || recording;

  function cleanup() {
    operation.current?.abort();
    operation.current = null;
    window.clearTimeout(timer.current);
    capture.current?.stop(true);
    capture.current = null;
    for (const item of drafts.current.values()) URL.revokeObjectURL(item.url);
    drafts.current.clear();
    written.current.clear();
  }

  useEffect(() => () => cleanup(), []);

  function reset() {
    cleanup();
    setBusy(false);
    setRecording(false);
    setNotice(null);
  }

  function begin(text: string) {
    if (operation.current) return null;
    const request = new AbortController();
    operation.current = request;
    setBusy(true);
    setNotice({ text, key });
    return request;
  }

  function finish(request: Operation) {
    if (operation.current !== request) return;
    operation.current = null;
    setBusy(false);
    setRecording(false);
  }

  async function commit(request: Operation, value: string | Blob | null) {
    try {
      const fresh = await saveReflection(key, value, request.signal);
      if (request.signal.aborted) return null;
      written.current.delete(key);
      const stored = drafts.current.get(key);
      if (stored && value instanceof Blob) stored.saved = true;
      else if (stored) {
        URL.revokeObjectURL(stored.url);
        drafts.current.delete(key);
      }
      apply(fresh);
      setNotice(null);
      return fresh;
    } catch (error) {
      if (!request.signal.aborted) setNotice({
        key, text: error instanceof Error ? error.message : "Could not save this note.", error: true,
      });
      return null;
    }
  }

  async function save(value: string | Blob | null) {
    const request = begin(value === null ? "Skipping this prompt…" : value instanceof Blob
      ? "Saving your voice note…" : "Saving your answer…");
    if (!request) return null;
    try { return await commit(request, value); } finally { finish(request); }
  }

  async function record() {
    if (capture.current) { capture.current.stop(); return; }
    const request = begin("Waiting for microphone access…");
    if (!request) return;
    try {
      const handle = await voiceSession.recordNote(request.signal);
      if (request.signal.aborted) { handle.stop(true); return; }
      capture.current = handle;
      timer.current = window.setTimeout(() => handle.stop(), key === "roar_2027" ? 120000 : 60000);
      setBusy(false);
      setRecording(true);
      setNotice({ key, text: "Recording… tap Stop when you’re done." });
      const blob = await handle.finished;
      if (request.signal.aborted) return;
      capture.current = null;
      setRecording(false);
      if (!blob?.size) {
        setNotice({ key, text: "No audio was captured. Try recording again.", error: true });
        return;
      }
      const previous = drafts.current.get(key);
      if (previous) URL.revokeObjectURL(previous.url);
      drafts.current.set(key, { blob, url: URL.createObjectURL(blob), saved: false });
      setBusy(true);
      setNotice({ key, text: "Saving your voice note…" });
      await commit(request, blob);
    } catch {
      if (!request.signal.aborted) setNotice({
        key, text: "Microphone unavailable. Allow access to record a voice note.", error: true,
      });
    } finally {
      if (operation.current === request) window.clearTimeout(timer.current);
      finish(request);
    }
  }

  function setAnswer(value: string) {
    written.current.set(key, value);
    setNotice(null);
    redraw(count => count + 1);
  }

  const normalText = changed ? "Unsaved changes"
    : hasResponse ? (savedText ? "Answer saved" : "Voice note saved")
    : Object.hasOwn(profile?.notes ?? {}, key) ? "Skipped" : "";
  const status = notice?.key === key ? notice : { text: normalText, error: false };

  return { answer, setAnswer, changed, status, busy, recording, isLocked, draft, save, record, reset,
    hasResponse, hasRecording: hasResponse && !savedText };
}

export function ReflectionNote({ editor, prompt }: { editor: ReturnType<typeof useNoteEditor>; prompt: string }) {
  const recordLabel = editor.recording ? "Stop recording" : editor.hasRecording || editor.draft ? "Record again" : "Record";
  return <div id="noteRecorder" className="note-recorder">
    <div className="typed-note">
      <label htmlFor="typedReply">Your answer</label>
      <textarea id="typedReply" className="field-textarea" rows={prompt === "name" ? 1 : 3}
        maxLength={prompt === "name" ? 80 : 6000} placeholder={prompt === "name" ? "Type or say your name" : "Type or record your answer"}
        disabled={editor.isLocked} value={editor.answer} onChange={event => editor.setAnswer(event.currentTarget.value)} />
    </div>
    <button id="recordNoteBtn" className="btn-call" type="button" title={recordLabel} aria-pressed={editor.recording}
      disabled={editor.busy} onClick={() => void editor.record()}>
      {recordLabel}
    </button>
    <audio id="notePlayback" controls preload="none" aria-label="Replay voice note"
      src={editor.draft?.url} hidden={editor.isLocked || !editor.draft} />
    <button id="retryNoteBtn" className="btn-ghost" type="button"
      hidden={editor.isLocked || !editor.draft || editor.draft.saved} onClick={() => {
        if (editor.draft) void editor.save(editor.draft.blob);
      }}>Retry saving</button>
    <p id="recordStatus" className="record-status" role="status" data-error={editor.status.error ? "" : undefined}>
      {editor.status.text}
    </p>
  </div>;
}
