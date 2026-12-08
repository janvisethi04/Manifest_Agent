export interface JourneyState {
  email: string;
  name: string;
  notes: Record<string, boolean>;
  typed_answers?: Record<string, string>;
  email_verification_available?: boolean;
  email_verified?: boolean;
}

export async function startJourney(email: string, signal: AbortSignal): Promise<JourneyState> {
  const response = await fetch("/api/journey", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    body: JSON.stringify({ email: email.trim().toLowerCase() }),
    signal,
  });
  if (!response.ok) {
    throw new Error(response.status === 422
      ? "Please enter a valid email address."
      : "Could not open your reflection. Try again.");
  }
  const data: JourneyState = await response.json();
  if (typeof data?.email !== "string" || typeof data?.name !== "string"
      || !data?.notes || typeof data.notes !== "object" || Array.isArray(data.notes)) {
    throw new Error("Could not open your reflection. Try again.");
  }
  return data;
}
