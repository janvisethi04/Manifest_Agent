"use client";

import { useEffect, useRef, useState } from "react";
import { BoardCard } from "./card";
import { boardPreview, type BoardPreview } from "./preview";

type Result =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "pending" }
  | { status: "ready"; data: BoardPreview };

export function BoardOutcome({ id, direct, onRender }: { id: string | null; direct: boolean; onRender: () => void }) {
  const [result, setResult] = useState<Result>({ status: "loading" });
  const [retry, setRetry] = useState("");
  const resend = useRef<AbortController | null>(null);

  useEffect(() => {
    let current = true;
    const request = direct && id ? boardPreview.read(id) : boardPreview.generate(id);
    void request.then(data => {
      if (!current) return;
      if (data?.status === "failed") setResult({ status: "error", message: "The board could not be prepared." });
      else if (data && (data.status === "ready" || data.status === "ok")) setResult({ status: "ready", data });
      else setResult({ status: "pending" });
    }).catch(error => {
      if (current && error?.name !== "AbortError") setResult({
        status: "error", message: error instanceof Error ? error.message : "Could not generate board right now.",
      });
    });
    return () => {
      current = false;
      boardPreview.cancel();
      resend.current?.abort();
    };
  }, [id, direct]);

  useEffect(() => onRender(), [result, onRender]);

  async function retryDelivery() {
    if (!id || resend.current) return;
    const abort = new AbortController();
    resend.current = abort;
    setRetry("Requesting email retry…");
    try {
      const response = await fetch("/api/board/jobs/" + encodeURIComponent(id) + "/resend", { method: "POST", signal: abort.signal });
      setRetry(response.ok ? "Email retry requested" : "Email retry is unavailable");
    } catch {
      if (!abort.signal.aborted) setRetry("");
    } finally {
      resend.current = null;
    }
  }

  return <div className="board-card">
    {result.status === "loading" && <>
      <h3>Creating your 2027 Vision Board…</h3>
      <p style={{ fontSize: ".83rem", color: "var(--muted)" }}>Preparing your private preview from what you shared.</p>
    </>}
    {result.status === "error" && <>
      <h3>Manifestation Board</h3><p role="status" style={{ fontSize: ".82rem", color: "var(--danger)" }}>{result.message}</p>
    </>}
    {result.status === "pending" && (direct || !id ? <p>Your vision board is still being prepared.</p>
      : <a href={"/?board=" + encodeURIComponent(id)}>Check your private board</a>)}
    {result.status === "ready" && <>
      <BoardCard board={result.data.board_data ?? {}} callId={id ?? undefined}
        photos={result.data.photos} photoErrors={result.data.photo_errors}
        miroUrl={result.data.miro_board_url}
        miroStatus={{ images: result.data.miro_images_added, error: result.data.miro_error }} />
      {direct && result.data.board_data?.generation_mode !== "privacy_hold" &&
        ["failed", "bounced"].includes(result.data.delivery_status ?? "") &&
        <button type="button" disabled={Boolean(retry)} onClick={() => void retryDelivery()}>
          {retry || "Retry email delivery"}
        </button>}
    </>}
  </div>;
}
