"use client";

import { createRoot, type Root } from "react-dom/client";

type CardData = {
  callId?: string;
  photos?: string[];
  photoErrors?: string[];
  miroUrl?: string;
  miroStatus?: { images?: string[]; error?: string };
  board: {
    generation_mode?: string;
    character_name?: string;
    user_name?: string;
    affirmation?: string;
    movie_scene?: string;
    grounding_story?: string;
    facets?: Record<string, string>;
    editorial?: { identity_confirmed?: boolean; ritual?: string; gift?: string };
    recommendations?: Array<{ url: string; title: string; start: string; access: string }>;
  };
};

const facets = [
  ["Meaning & Horizon", "meaning_and_horizon"],
  ["People & Support", "people_and_authority"],
  ["Time & Energy", "time_and_energy"],
  ["Thinking Habits", "thinking_habits"],
  ["Next Step", "unknowns_and_edges"],
  ["Friction & Reality", "friction_and_reality"],
];

function visibleBoardDetail(value?: string) {
  const detail = typeof value === "string" ? value.trim() : "";
  const empty = /^(?:none|n\/?a|unknown|pending|unsure|tbd|not yet|not (?:shared|provided|discussed|decided|set)(?: yet)?)[ .!?…]*$/i;
  return /[\p{L}\p{N}]/u.test(detail) && !empty.test(detail) ? detail : "";
}

function isHttps(url: string) {
  try { return new URL(url).protocol === "https:"; } catch { return false; }
}

export function BoardCard({ board, callId, photos, photoErrors, miroUrl, miroStatus }: CardData) {
  if (board.generation_mode === "privacy_hold") {
    return <>Your board is on hold because we could not safely apply a privacy request.</>;
  }
  const title = visibleBoardDetail(board.character_name);
  const scene = visibleBoardDetail(board.movie_scene);
  const firstStep = visibleBoardDetail(board.facets?.unknowns_and_edges);
  const grounding = visibleBoardDetail(board.grounding_story);
  const validMiroUrl = typeof miroUrl === "string" && /^https:\/\/miro\.com\/app\/board\//.test(miroUrl);
  const resources = (board.recommendations ?? []).filter(resource => isHttps(resource.url));
  const populated = facets.flatMap(([label, key]) => {
    const value = visibleBoardDetail(board.facets?.[key]);
    return value ? [<div className="board-facet" key={key}><strong>{label}</strong>{value}</div>] : [];
  });
  return <>
    <section className="board-mirror" aria-label="Your 2027 reflection">
      <h3>{title || "Your 2027 reflection"}</h3>
      {title && !board.editorial?.identity_confirmed && <p>Suggested future identity</p>}
      {scene && <p>{scene}</p>}
      {firstStep && <p><strong>My first step</strong> {firstStep}</p>}
      <div className="board-grid">
        <details className="board-facet"><summary>Voice Coach</summary><p>Currently unavailable.</p></details>
        <details className="board-facet"><summary>Recommendations</summary>
          {resources.length ? <ul>{resources.map(resource => <li key={resource.url}>
            <a href={resource.url} target="_blank" rel="noopener noreferrer">{resource.title}</a>
            <p>{resource.start} {resource.access}</p>
          </li>)}</ul> : <p>No verified resources match this vision yet.</p>}
        </details>
        <details className="board-facet"><summary>Daily Practice</summary><p>Currently unavailable.</p></details>
      </div>
    </section>
    <h3>✨ {board.user_name || "Your"}&apos;s 2027 Vision Board</h3>
    {board.character_name && <p style={{ fontSize: ".82rem", color: "#334155", marginTop: 4 }}>
      <strong>Future Self</strong> {board.character_name}</p>}
    {board.affirmation && <p style={{ fontSize: ".87rem" }}><em>{board.affirmation}</em></p>}
    {scene && <p style={{ fontSize: ".82rem", color: "#334155", marginTop: 4 }}><strong>Scene:</strong> {scene}</p>}
    {grounding && <p style={{ fontSize: ".82rem", color: "#334155", marginTop: 4 }}><strong>Grounding:</strong> {grounding}</p>}
    {board.editorial?.ritual && <p><strong>My daily ritual</strong> {board.editorial.ritual}</p>}
    {board.editorial?.gift && <p><strong>The gift of 2026</strong> {board.editorial.gift}</p>}
    {validMiroUrl ? <>
      <div style={{ margin: "10px 0" }}><a href={miroUrl} target="_blank" rel="noopener"
        style={{ display: "inline-block", padding: "9px 16px", borderRadius: 10, background: "linear-gradient(135deg,#06b6d4,#6366f1)",
          color: "#fff", fontSize: ".84rem", fontWeight: 600, textDecoration: "none" }}>Open Your Editable Miro Board →</a></div>
      {Array.isArray(miroStatus?.images) && miroStatus.images.length < 2 &&
        <p style={{ fontSize: ".78rem", color: "var(--muted)" }}>Your editable board is ready. Some artwork could not be added.</p>}
    </> : <p style={{ fontSize: ".78rem", color: "var(--muted)", margin: "6px 0" }}>
      {miroStatus?.error ? "Miro publishing failed. Your board preview is still available." : "Your private board preview is ready."}
    </p>}
    {populated.length > 0 && <div className="board-grid">{populated}</div>}
    {callId && photos?.filter(kind => kind === "avatar" || kind === "scene").map(kind => <img key={kind}
      src={`/api/board/jobs/${encodeURIComponent(callId)}/photos/${kind}`}
      alt={kind === "scene" ? "An imagined setting for your vision" : "An imagined, non-identifiable future self"}
      loading="lazy" style={{ display: "block", width: "100%", height: "auto", marginTop: 12, borderRadius: 12 }} />)}
    {Boolean(photoErrors?.length) && <p>Some photographs are currently unavailable.</p>}
  </>;
}

class BoardPresentation {
  private cards = new Map<HTMLElement, { root: Root; model: CardData }>();

  show(container: HTMLElement, board: CardData["board"], miroUrl?: string, miroStatus?: CardData["miroStatus"]) {
    let card = this.cards.get(container);
    if (!card) {
      container.replaceChildren();
      const content = document.createElement("div");
      container.append(content);
      card = { root: createRoot(content), model: { board } };
      this.cards.set(container, card);
    }
    card.model = { board, miroUrl, miroStatus };
    card.root.render(<BoardCard {...card.model} />);
  }

  photos(container: HTMLElement, callId: string, data: { photos?: string[]; photo_errors?: string[] }) {
    const card = this.cards.get(container);
    if (!card) return;
    Object.assign(card.model, { callId, photos: data.photos, photoErrors: data.photo_errors });
    card.root.render(<BoardCard {...card.model} />);
  }

  reset() {
    this.cards.forEach(({ root }) => root.unmount());
    this.cards.clear();
  }
}

declare global {
  interface Window {
    manifestBoardPresentation?: BoardPresentation;
  }
}

export const boardPresentation = new BoardPresentation();
