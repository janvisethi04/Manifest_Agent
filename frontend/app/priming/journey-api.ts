export interface JourneyState {
  email: string;
  name: string;
  notes: Record<string, boolean>;
  typed_answers?: Record<string, string>;
  email_verification_available?: boolean;
  email_verified?: boolean;
}

async function readState(response: Response, message: string): Promise<JourneyState> {
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data?.detail === "string" ? data.detail : message);
  if (typeof data?.email !== "string" || typeof data?.name !== "string" ||
      !data?.notes || typeof data.notes !== "object" || Array.isArray(data.notes)) throw new Error(message);
  return data;
}

export async function startJourney(email: string, signal: AbortSignal): Promise<JourneyState> {
  const response = await fetch("/api/journey", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    body: JSON.stringify({ finish_draft: true, email: email.trim().toLowerCase() }),
    signal,
  });
  if (!response.ok) {
    throw new Error(response.status === 422
      ? "Please enter a valid email address."
      : "Could not open your reflection. Try again.");
  }
  return readState(response, "Could not open your reflection. Try again.");
}

export async function beginDraft(signal?: AbortSignal) {
  return readState(await fetch("/api/journey/draft", { method: "POST", signal }), "Could not start reflection.");
}

export async function readJourney(signal: AbortSignal) {
  const response = await fetch("/api/journey", { cache: "no-store", signal });
  if (response.status === 401) return beginDraft(signal);
  return readState(response, "Could not open your reflection. Try again.");
}

export async function saveReflection(key: string, value: string | Blob | null, signal: AbortSignal) {
  const path = "/api/journey/notes/" + encodeURIComponent(key);
  if (value === null) {
    return readState(await fetch(path, { method: "DELETE", signal }), "Could not skip this prompt. Try again.");
  }
  const typed = typeof value === "string";
  return readState(await fetch(typed ? path + "/text" : path, {
    method: "PUT", signal,
    headers: { "Content-Type": typed ? "application/json" : value.type },
    body: typed ? JSON.stringify({ text: value }) : value,
  }), typed ? "Could not save your answer. Try again." : "Could not save this note.");
}

export async function verifyJourneyEmail(token: string | null, signal: AbortSignal) {
  const path = "/api/journey/email-verification";
  const response = await fetch(token ? path + "/confirm" : path, {
    method: "POST", signal,
    ...(token ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }) } : {}),
  });
  return response.ok;
}
