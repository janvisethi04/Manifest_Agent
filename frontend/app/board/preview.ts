import type { CardData } from "./card";

export type BoardPreview = {
  status: string;
  board_data?: CardData["board"];
  photos?: Array<"scene" | "avatar">;
  photo_errors?: string[];
  miro_images_added?: string[];
  miro_error?: string;
  miro_board_url?: string;
  delivery_status?: string;
};

function pauseForJob(signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    signal.throwIfAborted();
    const cancel = () => {
      window.clearTimeout(timer);
      reject(signal.reason);
    };
    const timer = window.setTimeout(() => {
      signal.removeEventListener("abort", cancel);
      resolve();
    }, 2000);
    signal.addEventListener("abort", cancel, { once: true });
  });
}

class PreviewRequest {
  private active: AbortController | null = null;

  cancel() {
    this.active?.abort();
    this.active = null;
  }

  async generate(callId: string | null) {
    this.cancel();
    const request = new AbortController();
    this.active = request;
    const signal = request.signal;
    try {
      const response = await fetch("/api/board/generate", {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ call_id: callId || null }), signal,
      });
      if (!response.ok) {
        throw new Error(response.status === 409
          ? "The preview is out of date. Reopen the board to refresh it."
          : "Could not generate board right now.");
      }
      let data: BoardPreview = await response.json();
      if (response.status !== 202) return data;
      if (!callId) throw new Error("A completed call is required.");
      const url = "/api/board/jobs/" + encodeURIComponent(callId);
      for (let attempt = 0; attempt < 90 && data.status !== "ready" && data.status !== "failed"; attempt++) {
        await pauseForJob(signal);
        const status = await fetch(url, { cache: "no-store", credentials: "same-origin", signal });
        if (status.ok) data = await status.json();
        else if (status.status === 401 || status.status === 403) throw new Error("Board access has expired.");
      }
      if (data.status === "failed") throw new Error("Could not generate board right now.");
      return data.status === "ready" ? data : null;
    } finally {
      if (this.active === request) this.active = null;
    }
  }

  async read(callId: string) {
    this.cancel();
    const request = new AbortController();
    this.active = request;
    try {
      const response = await fetch("/api/board/jobs/" + encodeURIComponent(callId),
        { cache: "no-store", credentials: "same-origin", signal: request.signal });
      if (!response.ok) throw new Error("Open this link in the browser where you started your reflection.");
      return await response.json() as BoardPreview;
    } finally {
      if (this.active === request) this.active = null;
    }
  }
}

export const boardPreview = new PreviewRequest();
