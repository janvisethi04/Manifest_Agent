# Manifest 2027 implementation and release gates

Status as of 8 December 2026. This build is intended for staging. The production release remains gated. Staging rollback point before this change is `98cd1d7aa6b87bc5135face51357d20f23667cec`.

## Requirement traceability

| Requirement | Implementation | Evidence or release gate |
| --- | --- | --- |
| Future-perspective HERO | `prompts.py` grounds the possible future in priming and Roar, and removes the forced bridge. | Prompt and voice regressions. Human evaluation of continuity, uncertainty, and naturalness on staging is required. |
| Natural conversation, corrections and memory | `conversation_context.py`, `memory.py` and `server.py` checkpoint trusted server turns and observe skips, corrections, privacy, and ordered concepts. | Mock reconnect, interruption recovery and profile tests. Semantic repeat prevention remains prompt-based. Concept tracking detects phrases and can miss paraphrases. Evaluate concept order and the 35–45% question-ending target across actual conversations. |
| Emotional and contextual understanding | `prompts.py` uses expressed evidence and explicit uncertainty. No audio traits determine ambition, psychological state or eligibility. | Emotional interpretation remains conversational. An evidence-scored recommendation rubric and approval of any consented audio signal are still needed. |
| Approved partners and verified recommendations | `resource_catalog.json`, `recommendations.py` and the board UI provide a versioned initial public catalog with timestamps, sources and starting steps. | Four primary-source public listings reviewed. Coverage is limited to current tags and catalog. Ethos, Flowing Indian, Qubit and Converse AI content awaits approval. |
| Personalized board and images | `miro_board.py` synthesizes editable objects. `board_images.py` validates independent assets and uses GPT Image with Gemini fallback. Photos are opt-in for previews. | Mocked Miro publication and image tests. Validate narrative evidence, image relevance, personal appearance safeguards, per-asset regeneration and both providers on synthetic dreams before fixing the production default. |
| Private Miro access | `miro_board.py` verifies private policy twice. `server.py` and `dashboard_capture.py` remove public sharing from the user journey. | Mock checks cover rejection and preventing content write without a verified policy. Audit legacy boards. Verify read/write roles using two recipient accounts and a negative anonymous access test. Keep Miro disconnected from delivery until recipient permission is proven. |
| Verified email and durable delivery | `email_verification.py`, `board_jobs.py`, `server.py` and the UI support one-use ownership challenges, protected preview retrieval, expiring job leases, an idempotent outbox, signature verification and bounded resend. | Local tests use a mock provider and demonstrate stale-claim recovery, second-browser isolation, one-time verification, authenticated webhook and duplicate event handling. Real Resend delivery, sender DNS and recovery are unverified. Links currently require the originating browser. |
| Performance and reliability | Input and transport bounds, independent provider work for board/photos and email, cached synthesis, timeouts, interruption support. | Representative staging measurements and provider cost budgets remain open. See the target table below. |
| Production security | Origin and ownership checks, audience-bound verification, signed events, bounded image and audio checks, fixed provider destinations, sensitive output redaction. | Run dependency and application review. Establish storage encryption, abuse limits across instances, retention, deletion, incident procedures and encrypted backup/restore. No production release until critical and high findings are addressed. |
| Voice Coach and Daily Practice | UI exposes unavailable states without external links or official claims. | Requires approved specifications, consent and actual service destinations, including the approved Character Economics language. The three-door experience remains incomplete. |
| Staging, browsers and realistic scenarios | `qa_staging_hero.py`, `qa_staging_interruption.py`, local Python regressions and Chrome smoke. | Janvi and 20 synthetic live staging walkthroughs completed. The scripted batch used typed inputs producing live voice replies. One additional recording exercised spoken interruption. Unclear audio, real provider fault injection, broader browser/device coverage, and launch/2× peak remain open. |

## Reproducible local verification

```text
python -m unittest test_miro_board test_voice_session test_private_delivery
```

The 38 local Python regressions cover existing voice and board flows, ownership and photo isolation, verification, a simulated lost worker, signed delivery events, explicit requests in recommendations, and authoritative board input. Browser smoke covered the email gate, calendar back/next and skip, keyboard and microphone choices, recorder replay, retries, and the handoff to HERO. This used one local Chrome installation at both viewport sizes and mocked upstream responses.

On Render staging, all 20 synthetic scenarios and the separate Janvi rerun returned live spoken responses. The sessions covered technical and nontechnical dreams, uncertainty, Hinglish, skipped prompts, a short reply and an early exit. Janvi’s rerun used an explicitly hypothetical 2027 opening and a concrete suggestion about expressing ideas through her existing habit. The privacy fixture held the board. The three board checks returned no public Miro link and denied anonymous access with HTTP 401. Durable jobs, photos and delivery are disabled on this hosted staging service pending configuration. The batch used at most two simultaneous sessions. Of 21 replies after a user turn, five ended with a question (24%). The short scripts give smoke evidence and fall below the 35–45% conversational target. The live run does not establish semantic question deduplication or reliable concept order.

The staging checks can be reproduced with synthetic data:

```text
python qa_staging_hero.py
python qa_staging_hero.py --batch
python qa_staging_interruption.py <synthetic-16k-mono-pcm.wav>
```

## Performance release targets

| Metric | Target | Representative evidence |
| --- | --- | --- |
| First audible voice response | p50 ≤ 1 s and p95 ≤ 2.5 s | Staging received the first WebSocket audio frame at p50 1.14 s and p95 1.39 s across 21 typed replies. The median proxy exceeds the target. This measures network receipt before playback. |
| Barge-in cancellation | p95 ≤ 250 ms | One synthetic spoken interruption yielded a server cancellation signal 640 ms after clip transmission began. The transcript came through. Audible cancellation p95 remains unverified. |
| Initial LCP | p75 ≤ 2.5 s | One Chrome sample per viewport on staging, 2.11 s desktop and 1.91 s mobile emulation. Representative p75 remains unverified. |
| Board readiness | p95 ≤ 5 min | One synchronous private preview for Janvi took 12.36 s in model mode. Photo generation, job queue performance and real Miro publishing are still pending. |
| Email submission | ≤ 60 s from access-validated readiness for verified recipients | Pending real sender integration and webhook timestamps. Record the user's 24-hour delivery target separately using confirmed delivery timestamps. |
| Finalized recording loss, unintended duplicate boards or successful emails, and cross-user leakage | Zero in recovery and isolation tests | Targeted fixture coverage exists. Run the full load and fault matrix with real integrations. |

## Threat model and operating limits

- A visitor with the same email address or a known call ID can try to access a board. The app uses the originating browser's high-entropy HTTP-only cookie for ownership and returns no board or photo from a different profile. Ownership recovery across browsers and devices needs its own secured design.
- An external page can try to initiate a cross-origin voice call. The WebSocket checks Origin and a browser-owned Roar. Set the canonical HTTPS origin in deployments and enforce request-size and WebSocket connection limits at the edge.
- Reflection text and model output are untrusted. Provider URLs are fixed, URLs suggested to the user come from a reviewed catalog, and board text is escaped for the display surface. Privacy parsing is conservative for detected ambiguous exclusions but remains pattern-driven. Test multilingual, semantic and indirect prompt-injection and exclusion cases before export.
- A system operator or compromised host can access files or issue provider calls. Run a single app process with encrypted persistent storage and scoped secrets. No checks currently prove disk encryption, backup retention, deletion propagation or restorability. Document the recording purpose/retention and confirm consent flows before launch.
- A forged webhook or queue retry can report false delivery or send duplicates. Signed events have a five-minute window and event-id deduplication. The sender uses idempotency keys per call and resend sequence. Exercise real replay, crash timing, provider idempotency expiry, bounce and complaint handling.
- Previously public Miro boards can remain accessible independently of the new app code. Use the controlled Miro workspace to inventory and revoke legacy public access where authorized.

## Staging configuration and release order

1. Use `.env.example` with isolated provider keys, a protected persistent profile and SQLite volume, and a synthetic test sender and recipient. Leave publishing and delivery disabled until confirmed. SQLite and JSON profiles are currently a single-instance deployment.
2. Configure verification and the preflight webhook with a scoped Resend key, a verified sender and an HTTPS origin. Validate SPF, DKIM, DMARC, delivery, bounce and resend receipts.
3. Configure a controlled Miro workspace and test publisher, invited recipient and unauthenticated access separately. Attach recipient-specific Miro access only after that evidence is recorded.
4. Supply the approved partner and program material and expected peak concurrency. Run the behavioral, performance, browser, access and provider-failure release suite with synthetic data. Record actual results against the table before requesting production authorization.
