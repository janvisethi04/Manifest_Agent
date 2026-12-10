"use client";

export type CardData = {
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
    recommendations?: Array<{ url: string; title: string; start: string; access: string; why_it_fits?: string }>;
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
  // Older browser sessions can still hold board data with placeholder strings.
  const placeholder = /^(?:not yet|n\/?a|none(?: shared| provided)?|unknown|tbd|pending|unsure|(?:i )?(?:do not|don['’]t) (?:know|want to (?:answer|say|share)\b.*)|i(?:['’]m| am) not sure(?: yet)?|(?:i(?:['’]d| would) )?(?:rather not|prefer not to) (?:answer|say|share)\b.*|(?:let['’]s |please )?skip\b.*|nothing (?:shared|provided)(?: yet)?|not (?:shared|provided|discussed|decided|set)(?: yet)?|no (?:[\w]+[ -])*?(?:information|details?|blockers?|story|plans?|dates?|steps?|timing|answers?|habits?)(?: (?:shared|provided|given|set|discussed|decided))?(?: yet)?|to be decided when i['’]m ready|to explore as i take my next step|clarity and purpose in 2027|trusted people and collaborators|living 2027 with calm clarity)[ .!?…]*$/i;
  const legacyOpenDetail = /\b(?:we|i|the user) (?:haven['’]t|hasn['’]t|have not|has not) (?:talked about|discussed|decided|chosen|picked|set|shared)\b[^.!?]*\byet[ .!?…]*$|^decide on the specific timing for the trip[ .!?]*$/i;
  const hasContent = /[\p{L}\p{N}]/u.test(detail);
  return hasContent && !placeholder.test(detail) && !legacyOpenDetail.test(detail) ? detail : "";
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
        <details className="board-facet">
          <summary>Voice Coach</summary>
          <p>Currently unavailable — awaiting approved Voice Coach specification.</p>
        </details>
        <details className="board-facet">
          <summary>Recommendations ({resources.length})</summary>
          {resources.length ? <ul>{resources.map(resource => <li key={resource.url}>
            <a href={resource.url} target="_blank" rel="noopener noreferrer">{resource.title}</a>
            {resource.why_it_fits && <p>{resource.why_it_fits}</p>}
            <p>{resource.start} {resource.access}</p>
          </li>)}</ul> : <p>No verified resources match this vision yet.</p>}
        </details>
        <details className="board-facet">
          <summary>Daily Practice</summary>
          <p>Currently unavailable — awaiting approved Flowing Indian &amp; Ethos specification.</p>
        </details>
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
