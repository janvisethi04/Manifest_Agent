"use client";

import { useEffect, useState, type CSSProperties } from "react";

const glitterPositions = [
  { top: "9%", left: "11%", dur: "3.8s", delay: "0s", glyph: "✦" },
  { top: "16%", left: "84%", dur: "4.6s", delay: "0.9s", glyph: "✧" },
  { top: "32%", left: "7%", dur: "5.1s", delay: "1.4s", glyph: "·" },
  { top: "41%", left: "92%", dur: "3.5s", delay: "0.4s", glyph: "✦" },
  { top: "63%", left: "10%", dur: "4.3s", delay: "1.9s", glyph: "✧" },
  { top: "74%", left: "88%", dur: "4.9s", delay: "0.7s", glyph: "✦" },
  { top: "86%", left: "22%", dur: "3.9s", delay: "1.1s", glyph: "·" },
  { top: "23%", left: "24%", dur: "4.4s", delay: "2.1s", glyph: "✧" },
];

const iamAffirmations = [
  "I AM GRATEFUL",
  "I ATTRACT ABUNDANCE",
  "I AM DIVINELY GUIDED",
  "I AM PROTECTED",
  "I AM AT PEACE",
  "AND SO IT IS DONE",
];

const sacredSigils = [
  {
    id: "infinity",
    label: "Infinity ∞",
    blessing: "Infinite possibilities, infinite blessings.",
    path: "M7 12c0-2.2 1.8-4 4-4 2.5 0 4 4 6 4 2.2 0 4-1.8 4-4s-1.8-4-4-4c-2.5 0-4 4-6 4-2.2 0-4 1.8-4 4s1.8 4 4 4c2.5 0 4-4 6-4 2.2 0 4 1.8 4 4",
    svg: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round">
        <path d="M18.178 8c5.096 0 5.096 8 0 8-5.095 0-7.133-8-12.739-8-4.585 0-4.585 8 0 8 5.606 0 7.644-8 12.74-8z" />
      </svg>
    ),
  },
  {
    id: "works-out",
    label: "Works Out",
    blessing: "Everything is always working out in my favor.",
    svg: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round">
        <path d="M12 4v16M5 11h14M7 7c2 4 8 4 10 0" />
        <circle cx="8" cy="4.5" r="1" fill="currentColor" />
        <circle cx="12" cy="3.5" r="1" fill="currentColor" />
        <circle cx="16" cy="4.5" r="1" fill="currentColor" />
      </svg>
    ),
  },
  {
    id: "love",
    label: "Abundant Love",
    blessing: "I attract and receive unconditional love in every form.",
    svg: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
        <path d="M12 20s-7-4.5-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.5-7 10-7 10z" />
        <path d="M12 7v5M9.5 9.5h5" />
      </svg>
    ),
  },
  {
    id: "protection",
    label: "Grounding",
    blessing: "I am grounded, protected, and surrounded by light.",
    svg: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round">
        <ellipse cx="12" cy="12" rx="4.5" ry="7" />
        <path d="M12 9.5c1.5 0 2 1.2 1.5 2.5-.6 1.4-2.4 1.6-2.8.2" />
        <circle cx="12" cy="3" r="1" fill="currentColor" />
        <circle cx="12" cy="21" r="1" fill="currentColor" />
        <circle cx="4" cy="12" r="1" fill="currentColor" />
        <circle cx="20" cy="12" r="1" fill="currentColor" />
      </svg>
    ),
  },
  {
    id: "creation",
    label: "Creation",
    blessing: "My spoken intentions take form with ease and grace.",
    svg: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
        <path d="M12 3v9M9 6l6-2M9 9l6-2M12 12l5 4.5-5 4.5-5-4.5z" />
      </svg>
    ),
  },
  {
    id: "success",
    label: "Success",
    blessing: "I am aligned with my purpose and welcome radiant success.",
    svg: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round">
        <path d="M12 20V5l5 4-5 4 6 6" />
        <circle cx="12" cy="3" r="1" fill="currentColor" />
      </svg>
    ),
  },
];

const noteStorageKey = "manifest_2027_personal_note";

function ChandelierSvg() {
  return (
    <svg viewBox="0 0 72 96" fill="none" stroke="currentColor" strokeWidth="1.15" strokeLinecap="round">
      <path d="M36 0v18M18 18c8 7 28 7 36 0M12 30c12 10 36 10 48 0" />
      <path d="M18 18v26M36 18v44M54 18v26" strokeDasharray="2 2.5" />
      <path d="M36 62l3 6-3 6-3-6z" fill="currentColor" opacity="0.85" />
      <path d="M18 44l2 4.5-2 4.5-2-4.5z" fill="currentColor" opacity="0.7" />
      <path d="M54 44l2 4.5-2 4.5-2-4.5z" fill="currentColor" opacity="0.7" />
      <path d="M27 28a5 5 0 1 0 5 5 3.8 3.8 0 0 1-5-5z" fill="currentColor" opacity="0.8" />
      <circle cx="36" cy="18" r="2" fill="currentColor" />
    </svg>
  );
}

export function CelestialChandeliers() {
  return (
    <>
      <div className="chandelier-wrap chandelier-left" aria-hidden="true"><ChandelierSvg /></div>
      <div className="chandelier-wrap chandelier-right" aria-hidden="true"><ChandelierSvg /></div>
    </>
  );
}

export function GlitterField() {
  return (
    <div className="glitter-field" aria-hidden="true">
      {glitterPositions.map((spark, index) => (
        <span
          key={index}
          className="glitter-spark"
          style={{
            top: spark.top,
            left: spark.left,
            "--twinkle-dur": spark.dur,
            "--twinkle-delay": spark.delay,
          } as CSSProperties}
        >
          {spark.glyph}
        </span>
      ))}
    </div>
  );
}

export function MysticEyeCrest() {
  return (
    <div className="mystic-eye-badge" aria-hidden="true">
      <span className="celestial-line" />
      <span>☽</span>
      <svg className="mystic-eye-svg" viewBox="0 0 42 26" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round">
        <path d="M3 13c5.5-7 12-9.5 18-9.5S33.5 6 39 13c-5.5 7-12 9.5-18 9.5S8.5 20 3 13z" />
        <circle cx="21" cy="13" r="4.6" />
        <circle cx="21" cy="13" r="1.8" fill="currentColor" />
        <path d="M21 1v2.5M21 22.5V25M11 3.5l1.5 2M31 3.5l-1.5 2" />
      </svg>
      <span>✦</span>
      <span className="celestial-line" />
    </div>
  );
}

export function MeditationAffirmationHalo() {
  return (
    <>
      <div className="meditation-cue" aria-hidden="true">
        <span className="meditation-dot" />
        <span>Breathe in gratitude · Speak your 2027 reality</span>
      </div>
      <div className="meditation-halo" aria-label="Manifestation affirmations">
        {iamAffirmations.map(text => (
          <span key={text} className="iam-chip">✦ {text}</span>
        ))}
      </div>
    </>
  );
}

export function ManifestationSanctuary() {
  const [open, setOpen] = useState(false);
  const [activeSigil, setActiveSigil] = useState<string>("infinity");
  const [note, setNote] = useState("I deserve it. I attract it. I receive it. I am it.");

  useEffect(() => {
    try {
      const saved = localStorage.getItem(noteStorageKey);
      if (saved) setNote(saved);
    } catch { /* Storage may be unavailable. */ }
  }, []);

  const selectedSigil = sacredSigils.find(s => s.id === activeSigil) ?? sacredSigils[0];

  return (
    <div className="sanctuary-drawer">
      <div className="sanctuary-toggle-row">
        <button
          type="button"
          className="sanctuary-pill-btn"
          aria-expanded={open}
          onClick={() => setOpen(v => !v)}
        >
          {open ? "✦ Hide Intention Notes & Sigils" : "✧ Intention Notes, Sigils & Quotes"}
        </button>
      </div>
      {open && (
        <div className="sanctuary-grid">
          <div className="dream-note-card">
            <div className="dream-note-header">
              <span>♡ Thank You, Universe</span>
              <span>☽ ✦ ☼</span>
            </div>
            <p className="dream-note-quote">
              “Manifest it — your dreams are real. Trust the Universe.”
            </p>
            <textarea
              className="dream-note-input"
              aria-label="Personal manifestation note"
              placeholder="Write your manifestation affirmation or gratitude note…"
              value={note}
              onChange={event => {
                const value = event.target.value;
                setNote(value);
                try { localStorage.setItem(noteStorageKey, value); } catch { /* ignore */ }
              }}
            />
          </div>
          <div className="dream-note-card">
            <div className="dream-note-header">
              <span>✦ Sacred Intention Sigils</span>
              <span style={{ fontSize: "0.78rem" }}>{selectedSigil.label}</span>
            </div>
            <p className="dream-note-quote" style={{ fontSize: "0.88rem" }}>
              {selectedSigil.blessing}
            </p>
            <div className="sigil-grid">
              {sacredSigils.map(sigil => (
                <button
                  key={sigil.id}
                  type="button"
                  className="sigil-card"
                  aria-pressed={sigil.id === activeSigil}
                  onClick={() => setActiveSigil(sigil.id)}
                >
                  {sigil.svg}
                  <span>{sigil.label}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

const footerQuotes = [
  "“The Universe is always working in my favor.”",
  "“Dear Universe, show me how good it gets.”",
  "“I am grateful — and so it is done.”",
  "“What I seek is already seeking me in divine timing.”",
];

export function CelestialTopBanner() {
  return (
    <header className="celestial-topbar">
      <GlitterField />
      <CelestialChandeliers />
      <div className="topbar-symbols" aria-hidden="true">
        <span>☽</span>
        <span>✦</span>
        <svg className="mystic-eye-svg" viewBox="0 0 42 26" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round">
          <path d="M3 13c5.5-7 12-9.5 18-9.5S33.5 6 39 13c-5.5 7-12 9.5-18 9.5S8.5 20 3 13z" />
          <circle cx="21" cy="13" r="4.6" />
          <circle cx="21" cy="13" r="1.8" fill="currentColor" />
          <path d="M21 1v2.5M21 22.5V25M11 3.5l1.5 2M31 3.5l-1.5 2" />
        </svg>
        <span>∞</span>
        <span>☼</span>
      </div>
      <h2 className="topbar-title">Manifest It</h2>
      <p className="topbar-sub">Your Dreams Are Real · Trust The Universe · 2027 Sanctuary</p>
    </header>
  );
}

export function CosmicFooterSanctuary() {
  const [activeSigil, setActiveSigil] = useState<string>("infinity");
  const [note, setNote] = useState("I deserve it. I attract it. I receive it. I am it.");

  useEffect(() => {
    try {
      const saved = localStorage.getItem(noteStorageKey);
      if (saved) setNote(saved);
    } catch { /* Storage may be unavailable. */ }
  }, []);

  const selectedSigil = sacredSigils.find(s => s.id === activeSigil) ?? sacredSigils[0];

  return (
    <section className="cosmic-footer-grid" aria-label="Manifestation Sanctuary">
      <article className="cosmic-card">
        <GlitterField />
        <div className="cosmic-card-head">
          <span>✦ Manifestation Quotes</span>
          <span>☽ ☼</span>
        </div>
        <div className="cosmic-quote-list">
          {footerQuotes.map(quote => (
            <p key={quote} className="cosmic-quote-item">{quote}</p>
          ))}
        </div>
      </article>

      <article className="cosmic-card">
        <GlitterField />
        <div className="cosmic-card-head">
          <span>☼ Meditation &amp; Alignment</span>
          <span>∞</span>
        </div>
        <div className="meditation-lotus-row">
          <svg viewBox="0 0 36 36" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M18 6c3 4.5 4.5 8.5 4.5 12.5S20.5 26 18 28c-2.5-2-4.5-5.5-4.5-9.5S15 10.5 18 6z" />
            <path d="M18 28c-5.5-1-9.5-4.5-11-9.5 3.5-1 7 0 9.5 2.5M18 28c5.5-1 9.5-4.5 11-9.5-3.5-1-7 0-9.5 2.5" />
            <circle cx="18" cy="3.5" r="1.2" fill="currentColor" />
          </svg>
          <p>Close your eyes for one deep breath. Feel your 2027 vision as already lived, already yours.</p>
        </div>
        <div className="meditation-halo" style={{ margin: 0 }}>
          {["I AM HEALTHY", "I AM LOVED", "I AM WEALTHY", "I AM CONFIDENT", "I AM STRONG", "I AM ENOUGH"].map(item => (
            <span key={item} className="iam-chip">✦ {item}</span>
          ))}
        </div>
      </article>

      <article className="cosmic-card">
        <GlitterField />
        <div className="cosmic-card-head">
          <span>♡ Intention Note &amp; Sigils</span>
          <span style={{ fontSize: "0.82rem" }}>{selectedSigil.label}</span>
        </div>
        <textarea
          className="dream-note-input"
          aria-label="Sanctuary manifestation note"
          placeholder="Write your manifestation affirmation or gratitude note…"
          value={note}
          onChange={event => {
            const value = event.target.value;
            setNote(value);
            try { localStorage.setItem(noteStorageKey, value); } catch { /* ignore */ }
          }}
        />
        <p className="dream-note-quote" style={{ margin: 0, fontSize: "0.85rem" }}>
          ✦ {selectedSigil.blessing}
        </p>
        <div className="sigil-grid">
          {sacredSigils.map(sigil => (
            <button
              key={sigil.id}
              type="button"
              className="sigil-card"
              aria-pressed={sigil.id === activeSigil}
              onClick={() => setActiveSigil(sigil.id)}
            >
              {sigil.svg}
              <span>{sigil.label}</span>
            </button>
          ))}
        </div>
      </article>
    </section>
  );
}
